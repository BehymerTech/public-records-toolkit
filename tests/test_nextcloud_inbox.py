"""tool-nextcloud-inbox: pulls new files from a Nextcloud folder (WebDAV) into the dropbox, which files them. Runs against a small fake
WebDAV server on 127.0.0.1 that speaks the parts of Nextcloud's API the connector uses (PROPFIND Depth 1, GET, MKCOL, MOVE)."""
import base64, datetime, email.utils, http.server, json, os, shutil, sys, tempfile, threading, unittest, urllib.parse
from pathlib import Path
from xml.sax.saxutils import escape
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import config, run as runner, schedule, secrets

CONN = ROOT / "connectors"
NC = CONN / "tools" / "nextcloud-inbox"
USER, PASSWORD = "orla", "test-app-pass-11111"
PREFIX = f"/remote.php/dav/files/{USER}/"


class FakeNextcloud:
    def __init__(self):
        self.files = {}          # path -> {data, mtime, etag, id}
        self.dirs = {""}
        self.n = 0
        self.moves = []
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def rel(self):
                p = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                return p[len(PREFIX):].strip("/") if p.startswith(PREFIX) else None

            def authed(self):
                ok = self.headers.get("Authorization") == "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
                if not ok:
                    self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers()
                return ok

            def reply(self, code, body=b"", ctype="text/plain"):
                self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)

            def do_PROPFIND(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not self.authed():
                    return
                r = self.rel()
                if r not in fake.dirs:
                    return self.reply(404)
                kids = [d for d in fake.dirs if d and (d.rsplit("/", 1)[0] if "/" in d else "") == r]
                files = [f for f in fake.files if (f.rsplit("/", 1)[0] if "/" in f else "") == r]
                def resp(path, is_dir, f=None):
                    href = urllib.parse.quote(PREFIX + path + ("/" if is_dir and path else ""))
                    props = "<d:resourcetype><d:collection/></d:resourcetype>" if is_dir else (
                        f"<d:resourcetype/><d:getcontentlength>{len(f['data'])}</d:getcontentlength>"
                        f"<d:getlastmodified>{email.utils.format_datetime(f['mtime'], usegmt=True)}</d:getlastmodified>"
                        f"<d:getetag>&quot;{f['etag']}&quot;</d:getetag><oc:fileid>{f['id']}</oc:fileid>")
                    return f"<d:response><d:href>{escape(href)}</d:href><d:propstat><d:prop>{props}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                body = '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">' + resp(r, True) + \
                    "".join(resp(d, True) for d in kids) + "".join(resp(f, False, fake.files[f]) for f in files) + "</d:multistatus>"
                self.reply(207, body.encode(), "application/xml")

            def do_GET(self):
                if not self.authed():
                    return
                f = fake.files.get(self.rel())
                self.reply(200, f["data"], "application/octet-stream") if f else self.reply(404)

            def do_MKCOL(self):
                if not self.authed():
                    return
                r = self.rel()
                if r in fake.dirs:
                    return self.reply(405)
                fake.dirs.add(r); self.reply(201)

            def do_MOVE(self):
                if not self.authed():
                    return
                src = self.rel()
                dest = urllib.parse.unquote(urllib.parse.urlsplit(self.headers["Destination"]).path)[len(PREFIX):].strip("/")
                if src not in fake.files:
                    return self.reply(404)
                if dest in fake.files:
                    return self.reply(412)
                if (dest.rsplit("/", 1)[0] if "/" in dest else "") not in fake.dirs:
                    return self.reply(409)
                fake.files[dest] = fake.files.pop(src); fake.moves.append((src, dest)); self.reply(201)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def put(self, path, data, age_minutes=30):
        self.n += 1
        parts = path.split("/")
        for i in range(1, len(parts)):
            self.dirs.add("/".join(parts[:i]))
        self.files[path] = {"data": data, "mtime": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(minutes=age_minutes),
                            "etag": f"e{self.n}", "id": str(1000 + self.n) if path not in self.files else self.files[path]["id"]}

    def close(self):
        self.httpd.shutdown(); self.httpd.server_close()


class NextcloudInbox(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.nc = FakeNextcloud()
        self.nc.dirs.add("Case dropbox")
        os.environ["NEXTCLOUD_APP_PASSWORD"] = PASSWORD
        self.inputs = {"url": self.nc.url, "user": USER, "folder": "Case dropbox"}

    def tearDown(self):
        os.environ.pop("NEXTCLOUD_APP_PASSWORD", None)
        self.nc.close(); shutil.rmtree(self.tmp)

    def inbox(self):
        return sorted(p.name for p in (self.case / "dropbox" / "inbox").iterdir() if not p.name.endswith(".source.json"))

    def test_new_files_land_in_the_inbox_with_their_source_and_move_to_processed(self):
        self.nc.put("Case dropbox/letter.txt", b"A letter from the Northwind clerk.")
        self.nc.put("Case dropbox/scans/minutes.txt", b"Riverton board minutes.")
        out = runner.run_job(NC, self.case, self.inputs)
        self.assertEqual((out["dropbox_added"], out["quiet"]), (2, False))
        self.assertEqual(self.inbox(), ["letter.txt", "minutes.txt"])
        side = json.loads((self.case / "dropbox" / "inbox" / "letter.txt.source.json").read_text())
        self.assertIn("pulled from Nextcloud", side["provided"]); self.assertIn("Case dropbox, file letter.txt", side["provided"])
        self.assertNotIn("title", side)                                           # the item is titled from the file, not from the folder
        self.assertNotIn(PASSWORD, json.dumps(out) + json.dumps(side))
        self.assertEqual(sorted(self.nc.files), ["Case dropbox/Processed/letter.txt", "Case dropbox/Processed/scans/minutes.txt"])   # subfolder kept
        again = runner.run_job(NC, self.case, self.inputs)                       # the processed folder is never read again
        self.assertEqual((again["dropbox_added"], again["quiet"]), (0, True))

    def test_leave_mode_pulls_once_and_again_only_when_the_file_changes(self):
        self.nc.put("Case dropbox/a.txt", b"first version")
        inp = {**self.inputs, "after": "leave"}
        self.assertEqual(runner.run_job(NC, self.case, inp)["dropbox_added"], 1)
        self.assertEqual(runner.run_job(NC, self.case, inp)["dropbox_added"], 0)
        self.assertIn("Case dropbox/a.txt", self.nc.files)
        self.nc.put("Case dropbox/a.txt", b"second version")                    # replaced: new ETag, same file id
        self.assertEqual(runner.run_job(NC, self.case, inp)["dropbox_added"], 1)

    def test_files_still_changing_and_unread_kinds_are_left(self):
        self.nc.put("Case dropbox/fresh.txt", b"just uploaded", age_minutes=0)
        self.nc.put("Case dropbox/tool.exe", b"MZ binary")
        self.nc.put("Case dropbox/.hidden.txt", b"desktop client note")
        out = runner.run_job(NC, self.case, self.inputs)
        self.assertEqual((out["dropbox_added"], out["waiting"], out["not_read"]), (0, ["fresh.txt"], ["tool.exe"]))
        self.assertEqual(sorted(self.nc.files), ["Case dropbox/.hidden.txt", "Case dropbox/fresh.txt", "Case dropbox/tool.exe"])
        self.assertEqual(runner.run_job(NC, self.case, {**self.inputs, "settle_minutes": 0})["dropbox_added"], 1)

    def test_a_taken_name_in_processed_is_never_overwritten(self):
        self.nc.put("Case dropbox/Processed/a.txt", b"older")
        self.nc.put("Case dropbox/a.txt", b"newer")
        runner.run_job(NC, self.case, self.inputs)
        self.assertEqual(self.nc.files["Case dropbox/Processed/a.txt"]["data"], b"older")
        self.assertEqual(self.nc.files["Case dropbox/Processed/a (2).txt"]["data"], b"newer")

    def test_wrong_password_missing_folder_and_plain_http_are_explained(self):
        os.environ["NEXTCLOUD_APP_PASSWORD"] = "wrong-pass"
        with self.assertRaisesRegex(runner.ConnectorError, "app password"):
            runner.run_job(NC, self.case, self.inputs)
        os.environ["NEXTCLOUD_APP_PASSWORD"] = PASSWORD
        with self.assertRaisesRegex(runner.ConnectorError, "does not exist"):
            runner.run_job(NC, self.case, {**self.inputs, "folder": "Nope"})
        with self.assertRaisesRegex(runner.ConnectorError, "use https"):
            runner.run_job(NC, self.case, {**self.inputs, "url": "http://cloud.example.org"})

    def test_saved_config_runs_often_and_files_what_it_pulled_at_once(self):
        specs = config.discover(CONN)
        os.environ.pop("NEXTCLOUD_APP_PASSWORD")                                # a saved config uses its own password, not the server's
        config.save(self.case, specs, "nextcloud", "tool-nextcloud-inbox", self.inputs, schedule="often", credentials={"NEXTCLOUD_APP_PASSWORD": PASSWORD})
        self.nc.put("Case dropbox/note.txt", b"Orla Quennell wrote to the Northwind Gazette about the Riverton budget.")
        res = schedule.run_due(self.case, CONN, log=lambda m: None)
        self.assertEqual(res, [("nextcloud", "done")])
        self.assertEqual(self.inbox(), [])                                        # filed straight away by the dropbox, not left for the next sweep
        hist = [j for j in schedule.history(self.case) if j.get("config") == "nextcloud"]
        self.assertTrue(hist[-1]["result"]["filed"][0]["ev_id"].startswith("EV-"))
        lines = (self.case / "runs" / "runs.jsonl").read_text().count("\n")
        later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=6)
        for k in range(3):                                                        # empty checks do not grow the run history
            schedule.run_due(self.case, CONN, now=later + datetime.timedelta(minutes=6 * k), log=lambda m: None)
        self.assertEqual((self.case / "runs" / "runs.jsonl").read_text().count("\n"), lines)
        st = [s for s in schedule.statuses(self.case, CONN) if s["name"] == "nextcloud"][0]
        self.assertEqual(st["last_status"], "done")

    def test_the_app_password_belongs_to_each_config_and_never_to_the_config_file_or_api_tokens(self):
        specs = config.discover(CONN)
        os.environ.pop("NEXTCLOUD_APP_PASSWORD")
        self.nc.put("Case dropbox/a.txt", b"Northwind Gazette clipping.")
        self.nc.dirs.add("Other")
        saved = config.save(self.case, specs, "nc-one", "tool-nextcloud-inbox", self.inputs, schedule="often", credentials={"NEXTCLOUD_APP_PASSWORD": PASSWORD})
        config.save(self.case, specs, "nc-two", "tool-nextcloud-inbox", {**self.inputs, "folder": "Other"}, schedule="often", credentials={"NEXTCLOUD_APP_PASSWORD": "wrong-pass"})
        self.assertEqual(saved["credentials_set"], ["NEXTCLOUD_APP_PASSWORD"])
        text = (self.case / "config" / "connectors" / "nc-one.yaml").read_text()
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn("NEXTCLOUD_APP_PASSWORD", [t["name"] for t in secrets.status(self.case, specs)])   # not an API token
        self.assertEqual(runner.run_config(self.case, "nc-one", CONN)["dropbox_added"], 1)
        with self.assertRaisesRegex(runner.ConnectorError, "app password"):           # the other config keeps its own (wrong) password
            runner.run_config(self.case, "nc-two", CONN)
        config.save(self.case, specs, "nc-one", "tool-nextcloud-inbox", self.inputs, schedule="often")     # saving again without a password keeps it
        self.assertEqual(config.load(self.case, "nc-one")["credentials_set"], ["NEXTCLOUD_APP_PASSWORD"])
        secrets.config_clear(self.case, "nc-one", "NEXTCLOUD_APP_PASSWORD")
        st = [x for x in schedule.statuses(self.case, CONN) if x["name"] == "nc-one"][0]
        self.assertIn("enter it on this config", st["blocked"])                       # waits, does not fail
        with self.assertRaisesRegex(runner.ConnectorError, "enter it on the config nc-one"):
            runner.run_config(self.case, "nc-one", CONN)
        self.assertTrue(runner.once_blocked(self.case, specs["tool-nextcloud-inbox"]))

    def test_only_a_job_that_asks_for_it_may_run_every_check(self):
        specs = config.discover(CONN)
        with self.assertRaises(config.ConfigError):
            config.save(self.case, specs, "cl", "us-courtlistener", {"query": "x"}, schedule="often")
        with self.assertRaises(config.ConfigError):
            config.save(self.case, specs, "bk", "tool-backup", {}, schedule="often")


if __name__ == "__main__":
    unittest.main()
