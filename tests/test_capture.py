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

    def test_a_login_wall_is_filed_with_a_warning_and_an_unreachable_page_is_a_recorded_failure(self):
        r = self.cap("/wall")
        self.assertEqual(r["status"], "filed"); self.assertIn("login", r["warning"])
        m = self.cap("/missing"); self.assertIn("HTTP 404", m["warning"])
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
        from runner import config
        spec = config.discover(ROOT / "connectors")["tool-web-capture"]
        self.assertEqual((spec["kind"], spec["once"]), ("job", True))
        from runner import run as runner
        self.assertEqual(runner.once_blocked(self.case, spec), "")

if __name__ == "__main__":
    unittest.main()
