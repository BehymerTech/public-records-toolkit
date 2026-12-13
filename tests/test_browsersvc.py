import json, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import browsersvc, capture, ingest, socialcap, store

class Fake:
    """Stands in for docker: records commands; a crawl writes a .wacz holding the page text it is told to."""
    def __init__(self, text): self.calls, self.text, self.running = [], text, False
    def __call__(self, args, timeout=60, stream=None):
        self.calls.append(args)
        a = " ".join(args)
        if args[:2] == ["docker", "info"]: return 0, "29.1"
        if args[:3] == ["docker", "image", "inspect"]: return 0, "[]"
        if args[:2] == ["docker", "inspect"]: return (0, "true|2026-01-01T00:00:00Z") if self.running else (1, "")
        if args[:3] == ["docker", "run", "-d"]: self.running = True; return 0, "abc"
        if args[:2] == ["docker", "stop"]: self.running = False; return 0, ""
        if args[:2] == ["docker", "logs"]: return 0, ""
        if args[:2] == ["docker", "run"]:                                        # a crawl: ... -v HOME/profiles:/data/profiles -v HOME/crawls:/data image crawl name url out
            home = Path(args[args.index("-v") + 1].split(":")[0]).parent; out = args[-1]
            d = home / "crawls" / "collections" / out; d.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(d / f"{out}.wacz", "w") as z:
                z.writestr("datapackage.json", "{}"); z.writestr("pages/pages.jsonl", json.dumps({"format": "json-pages-1.0"}) + "\n" + json.dumps({"url": args[-2], "title": "t", "text": self.text}) + "\n")
            if stream: stream(json.dumps({"logLevel": "info", "context": "general", "message": "Crawling done"}))
            return 0, ""
        return 1, "unexpected " + a

class Browser(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case); ingest.build(self.case, self.case / "datastore" / "case.db")
        browsersvc.set_settings(self.case, home=str(self.tmp / "bt"))
        self.real = browsersvc.run_cmd; self.addCleanup(setattr, browsersvc, "run_cmd", self.real)
        self.real_which = browsersvc.shutil.which; browsersvc.shutil.which = lambda n: "/usr/bin/docker"; self.addCleanup(setattr, browsersvc.shutil, "which", self.real_which)

    def test_settings_validate_and_the_sign_in_is_published_where_local_only_says(self):
        self.assertTrue(browsersvc.settings(self.case)["local_only"])
        with self.assertRaises(ValueError): browsersvc.set_settings(self.case, port=99999)
        with self.assertRaises(ValueError): browsersvc.set_settings(self.case, image="bad image; rm")
        f = Fake(""); browsersvc.run_cmd = f
        browsersvc.login_start(self.case, "Facebook", "https://www.facebook.com/")
        run = next(c for c in f.calls if c[:3] == ["docker", "run", "-d"]); self.assertIn("127.0.0.1:9223:9223", run); self.assertEqual(run[-3:], ["profile", "facebook", "https://www.facebook.com/"])
        with self.assertRaises(ValueError): browsersvc.login_start(self.case, "x", "https://www.facebook.com/")             # one sign-in at a time
        browsersvc.login_stop(self.case); browsersvc.set_settings(self.case, local_only=False)
        browsersvc.login_start(self.case, "facebook", "https://www.facebook.com/")
        self.assertIn("0.0.0.0:9223:9223", [c for c in f.calls if c[:3] == ["docker", "run", "-d"]][-1])
        with self.assertRaises(ValueError): browsersvc.login_start(self.case, "x", "http://localhost/")                       # private addresses are refused

    def test_a_login_wall_in_the_capture_is_a_failed_test_and_the_log_records_everything(self):
        (Path(browsersvc.settings(self.case)["home"]) / "profiles").mkdir(parents=True, exist_ok=True)
        (Path(browsersvc.settings(self.case)["home"]) / "profiles" / "facebook.tar.gz").write_bytes(b"x")
        f = Fake("Log In Email or phone Password Forgot password? Create new account " * 3); browsersvc.run_cmd = f
        self.assertEqual(browsersvc.test_login(self.case, "facebook", "https://www.facebook.com/x")["works"], False)
        f.text = "Quarter group page. " * 40
        self.assertTrue(browsersvc.test_login(self.case, "facebook", "https://www.facebook.com/x")["works"])
        self.assertEqual(browsersvc.profiles(self.case)[0]["works"], True)
        self.assertIn("login facebook: test passed", browsersvc.read_log(self.case)); self.assertIn("crawl: info general: Crawling done", browsersvc.read_log(self.case))

    def test_a_refused_capture_is_taken_by_the_browser_service_when_a_login_is_saved(self):
        con = store.connect(self.case / "datastore" / "case.db"); acc = store.named(con, "Social", "@RiverClub (Facebook)"); con.commit(); con.close()
        url = "https://www.facebook.com/RiverClub"
        r0 = capture.run(self.case, url, entity_id=acc)                                                              # no saved login: handed to the AI pass only
        self.assertEqual(r0["status"], "rejected"); self.assertIn("CAP-", r0["task"])
        (Path(browsersvc.settings(self.case)["home"]) / "profiles").mkdir(parents=True, exist_ok=True)
        (Path(browsersvc.settings(self.case)["home"]) / "profiles" / "facebook.tar.gz").write_bytes(b"x")
        browsersvc.run_cmd = Fake("Riverton Club. 12 followers. Thanks to my sister Roe Casey. " * 5)
        r = capture.run(self.case, url, entity_id=acc)
        self.assertEqual(r["status"], "filed"); self.assertTrue(r["ev_id"]); self.assertEqual(r["task"], r0["task"])
        con = store.connect(self.case / "datastore" / "case.db")
        self.assertEqual(socialcap.last_capture(con, url)["ev_id"], r["ev_id"])
        row = con.execute("SELECT source_evidence, ai_state FROM actions WHERE ref=?", (r0["task"],)).fetchone()
        self.assertEqual(row, (r["ev_id"], "queued"))                                                                # the AI pass reads the page text from the evidence
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref LIKE 'CAP-%'").fetchone()[0], 1)

if __name__ == "__main__":
    unittest.main()
