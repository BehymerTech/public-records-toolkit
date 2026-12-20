import json
import http.server, shutil, sys, tempfile, threading, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import capture, ingest, store

BODY = "<html><head><title>Example Club</title></head><body><script>var x=1</script><h1>Example Club</h1><p>" + "We meet every week to practise and perform around the city. " * 12 + "</p></body></html>"

class Handler(http.server.BaseHTTPRequestHandler):
    pages = {}
    def do_GET(self):
        p = self.pages.get(self.path)
        if p is None:
            self.send_response(404); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(b"<html><body>Not found</body></html>"); return
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(p.encode())
    def log_message(self, *a):
        pass

class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"
    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        Handler.pages = {"/club": BODY, "/wall": "<html><title>Log in</title><body>Log in to continue</body></html>"}
        self.con = store.connect(self.case / "datastore" / "case.db"); self.addCleanup(self.con.close)
        self.eid = store.named(self.con, "Business", "Example Club"); self.con.commit()

    def cap(self, path, **kw):
        return capture.run(self.case, self.base + path, allow_private=True, render="html", **kw)

    def test_addresses_that_are_not_the_public_internet_are_refused(self):
        for bad in ("file:///etc/passwd", "ftp://example.com/x", "http://127.0.0.1/", "http://localhost:8770/", "http://10.0.0.5/", "http://192.168.1.1/x", "http://169.254.169.254/latest", "https://user:pw" + chr(64) + "93.184.216.34/", "nonsense"):
            with self.assertRaises(ValueError, msg=bad):
                capture.check_url(bad)
        self.assertEqual(capture.check_url("https://93.184.216.34/a#frag"), "https://93.184.216.34/a")

    def test_visible_text_and_fingerprint_ignore_scripts_and_spacing(self):
        t, text = capture.visible_text(BODY)
        self.assertEqual(t, "Example Club"); self.assertNotIn("var x", text); self.assertIn("We meet every week", text)
        self.assertEqual(capture.fingerprint("A  b\nC"), capture.fingerprint("a b c"))

    def test_a_page_is_filed_through_the_pipeline_tied_to_a_record_and_a_repeat_is_unchanged(self):
        r = self.cap("/club", entity_id=self.eid)
        self.assertEqual(r["status"], "filed", r)
        ev = r["ev_id"]; self.assertRegex(ev, r"^EV-\d{4}$")
        self.assertIn("We meet every week", " ".join(x[0] for x in self.con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND text_md IS NOT NULL", (ev,))))
        self.assertEqual(self.con.execute("SELECT source_location FROM evidence WHERE ev_id=?", (ev,)).fetchone()[0].startswith(self.base), True)
        f = self.con.execute("SELECT value, source_evidence FROM facts WHERE entity_id=? AND field='captured_page'", (self.eid,)).fetchone()
        self.assertEqual(f, (self.base + "/club", ev))
        again = self.cap("/club", entity_id=self.eid)
        self.assertEqual((again["status"], again["ev_id"]), ("unchanged", ev))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], self.con.execute("SELECT COUNT(*) FROM evidence WHERE ev_id<=?", (ev,)).fetchone()[0])      # nothing new filed
        Handler.pages["/club"] = BODY.replace("every week", "every month")
        changed = self.cap("/club", entity_id=self.eid)
        self.assertEqual(changed["status"], "filed"); self.assertNotEqual(changed["ev_id"], ev)
        self.assertEqual([c["status"] for c in capture.history(self.con, entity_id=self.eid)], ["filed", "unchanged", "filed"])

    def test_a_video_page_saves_the_recording_through_the_dropbox_not_a_picture_of_the_page(self):
        for u in ("https://www.youtube.com/watch?v=abcDEF12345", "https://youtu.be/abcDEF12345", "https://www.youtube.com/shorts/abcDEF12345",
                  "https://www.youtube.com/live/abcDEF12345", "https://vimeo.com/123456789"):
            self.assertTrue(capture.recording_page(u), u)
        for u in ("https://www.youtube.com/@somechannel", "https://www.youtube.com/playlist?list=PL1", "https://example.org/watch?v=abc", "https://vimeo.com/about"):
            self.assertFalse(capture.recording_page(u), u)
        asked = []
        def video(case, url, root):
            asked.append(url)
            inbox = Path(case) / "dropbox" / "inbox"; inbox.mkdir(parents=True, exist_ok=True)
            (inbox / "20250102_Board_meeting_abc.txt.source.json").write_text(json.dumps({"url": url, "title": "Board meeting", "provided": "downloaded with yt-dlp"}))
            (inbox / "20250102_Board_meeting_abc.txt").write_text("[00:00:05] The meeting of the Example Club board is called to order.\n")
            return {"file": "20250102_Board_meeting_abc.txt", "url": url, "summary": "saved"}
        url = "https://www.youtube.com/watch?v=abcDEF12345"
        r = capture.run(self.case, url, self.eid, allow_private=True, video=video,
                        opener=lambda *a, **k: self.fail("a video page is not fetched as a web page"), pdf=lambda *a: self.fail("a video page is not printed"))
        self.assertEqual((r["status"], asked), ("filed", [url]), r)
        self.assertRegex(r["ev_id"], r"^EV-\d+$")
        self.assertIn("recording filed as " + r["ev_id"], r["summary"])
        fact = self.con.execute("SELECT value, source_evidence, note FROM facts WHERE entity_id=? AND field='captured_page'", (self.eid,)).fetchone()
        self.assertEqual((fact[0], fact[1]), (url, r["ev_id"]))
        self.assertIn("recording saved", fact[2])
        row = self.con.execute("SELECT status, ev_id, note FROM web_captures WHERE url=?", (url,)).fetchone()
        self.assertEqual(row[:2], ("filed", r["ev_id"])); self.assertIn("yt-dlp", row[2])
        self.assertEqual(capture.active(self.case), [])
        # a recording that cannot be saved (private, a playlist, yt-dlp missing) files nothing and says why
        def refused(case, url, root):
            raise ValueError("yt-dlp is not installed on this machine")
        r2 = capture.run(self.case, "https://youtu.be/zzzzzzzzzzz", allow_private=True, video=refused)
        self.assertEqual(r2["status"], "failed"); self.assertIn("yt-dlp is not installed", r2["summary"])
        self.assertNotIn("ev_id", {k: v for k, v in r2.items() if v})

    def test_a_bot_check_page_is_rejected_not_filed(self):
        text = "www.example.org\nPerforming security verification\nThis website uses a security service to protect against malicious bots. This page is displayed while the website verifies you are not a bot."
        self.assertTrue(capture.wall_reason(text, "", 200, check_length=False))
        Handler.pages["/guard"] = "<html><title>Just a moment...</title><body><p>" + text + "</p></body></html>"
        r = self.cap("/guard")
        self.assertEqual(r["status"], "rejected", r)
        self.assertFalse(r.get("ev_id"))

    def test_a_capture_shows_as_in_progress_while_it_runs_and_not_after(self):
        seen = []
        real = capture.fetch                                               # look at the in-progress list while the page is being fetched
        capture.fetch = lambda url, op=None: (seen.extend(capture.active(self.case)), real(url))[1]
        self.addCleanup(setattr, capture, "fetch", real)
        r = self.cap("/club", entity_id=self.eid)
        self.assertEqual(r["status"], "filed", r)
        self.assertEqual([(x["url"], x["entity_id"], x["stage"]) for x in seen], [(self.base + "/club", self.eid, "loading the page")])
        self.assertEqual(capture.active(self.case), [])                    # gone once it ends
        self.assertEqual(capture.active(self.case, entity_id="someone-else"), [])
        p = capture.Progress(self.case, "https://example.org/x", self.eid); p.stage("recording")
        self.assertEqual([x["stage"] for x in capture.active(self.case, entity_id=self.eid)], ["recording"])
        p.row["pid"] = 999999999; p.stage("recording")                     # left by a process that died: dropped
        self.assertEqual(capture.active(self.case), [])
        self.assertFalse(p.path.exists())

    def test_a_login_wall_an_empty_page_and_an_error_page_are_rejected_not_filed(self):
        before = self.con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
        r = self.cap("/wall")
        self.assertEqual((r["status"], r["note"]), ("rejected", "could not be captured programmatically")); self.assertIn("could not be captured programmatically", r["summary"])
        Handler.pages["/form"] = "<html><body><h1>Welcome</h1><form>Email or phone number <input type='password'> Log In Forgot password? Create new account</form>" + "<p>text</p>" * 80 + "</body></html>"
        self.assertEqual(self.cap("/form")["status"], "rejected")
        m = self.cap("/missing"); self.assertEqual(m["status"], "rejected"); self.assertIn("HTTP 404", m["warning"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], before)                # nothing was filed
        self.assertEqual({c["status"] for c in capture.history(self.con)}, {"rejected"})
        dead = capture.run(self.case, "http://127.0.0.1:9/", allow_private=True, render="html")
        self.assertEqual(dead["status"], "failed")
        with self.assertRaises(ValueError):
            self.cap("/club", entity_id="no-such-record")

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
    def test_the_browser_copy_is_used_when_there_is_one_and_the_connector_is_listed(self):
        from test_pipeline import tiny_pdf
        pdfb = tiny_pdf("Example Club page printed by the browser " + "x" * 1200)
        r = capture.run(self.case, self.base + "/club", allow_private=True, pdf=lambda url, out: Path(out).write_bytes(pdfb) or True)
        self.assertEqual(r["status"], "filed"); self.assertIn("headless browser", r["note"])
        walled = tiny_pdf("Log In Email or phone number Password Forgot password " + "x" * 1000)             # the page printed fine, but what it shows is a login form
        Handler.pages["/club2"] = BODY.replace("every week", "every day")
        r2 = capture.run(self.case, self.base + "/club2", allow_private=True, pdf=lambda url, out: Path(out).write_bytes(walled) or True)
        self.assertEqual((r2["status"], r2["note"]), ("rejected", "could not be captured programmatically"))
        from runner import config
        spec = config.discover(ROOT / "connectors")["tool-web-capture"]
        self.assertEqual((spec["kind"], spec["once"]), ("job", True))
        from runner import run as runner
        self.assertEqual(runner.once_blocked(self.case, spec), "")

if __name__ == "__main__":
    unittest.main()
