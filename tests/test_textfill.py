"""Every evidence original gets searchable text (datastore/textfill.py), and error pages are never filed as evidence."""
import io, json, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import capture, ingest, store, textfill

class Backfill(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.con = store.connect(self.case / "datastore" / "case.db"); self.addCleanup(self.con.close)
        self.ev = "EV-9101"
        self.d = self.case / "investigation" / "evidence" / "items" / "EV-9101-campaign-finance-export"
        (self.d / "originals").mkdir(parents=True)
        files = {"contributions.csv": b"name,amount,committee\nQUENNELL, ORLA,250.00,Friends of Northwind\n",
                 "page.html": b"<html><head><title>t</title><script>var secret=1</script></head><body><p>Riverton Water Board minutes, item 4</p></body></html>",
                 "rows.json": json.dumps([{"donor": "Northwind Gazette", "amount": 75}]).encode(),
                 "film.mp4": b"\0" * 32}
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as z:
            z.writestr("inner/notes.txt", "Northwind trustee notes inside a zip")
        files["bundle.zip"] = zbuf.getvalue()
        self.con.execute("INSERT INTO evidence(ev_id,slug,title,folder,updated) VALUES (?,?,?,?,?)", (self.ev, "campaign-finance-export", "export", self.d.relative_to(self.case).as_posix(), "2026-12-19"))
        for n, b in files.items():
            (self.d / "originals" / n).write_bytes(b)
            self.con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes) VALUES (?,?,?,?,?,?)",
                             (store.new_id(), self.ev, (self.d / "originals" / n).relative_to(self.case).as_posix(), "original", Path(n).suffix, len(b)))
        self.con.commit()

    def mine(self):
        return sorted(s.name for e, d, s in textfill.unread(self.con, self.case) if e == self.ev)

    def test_each_original_without_text_is_read_in_its_own_way_and_becomes_searchable(self):
        self.assertEqual(self.mine(), ["bundle.zip", "contributions.csv", "page.html", "rows.json"])    # the recording is the transcription job's
        state = {}
        r = textfill.run(self.con, self.case, limit=100, state=state)
        store.rebuild_search(self.con); self.con.commit()
        self.assertEqual(self.mine(), [])
        text = {Path(p).name: t for p, t in self.con.execute("SELECT path, text_md FROM evidence_files WHERE ev_id=? AND role='text'", (self.ev,))}
        self.assertIn("QUENNELL, ORLA,250.00", text["contributions.txt"])
        self.assertIn("Riverton Water Board minutes", text["page.txt"]); self.assertNotIn("secret", text["page.txt"])
        self.assertIn("Northwind Gazette", text["rows.txt"])
        self.assertIn("inner/notes.txt", text["bundle.txt"]); self.assertIn("trustee notes inside a zip", text["bundle.txt"])
        self.assertEqual(len([x for x in r["read"] if x.startswith(self.ev)]), 4)
        hits = self.con.execute("SELECT COUNT(*) FROM evidence_files WHERE ev_id=? AND text_md LIKE '%QUENNELL%'", (self.ev,)).fetchone()[0]
        self.assertEqual(hits, 1)
        events = [a for (a,) in self.con.execute("SELECT action FROM evidence_events WHERE ev_id=?", (self.ev,))]
        self.assertEqual(events.count("text-added"), 4)
        self.assertEqual((self.d / "originals" / "contributions.csv").read_bytes()[:4], b"name")      # the original is untouched

    def test_a_pdf_saved_without_its_extension_is_read_as_a_pdf(self):
        import shutil as sh
        if not sh.which("pdftotext"):
            self.skipTest("poppler is not installed")
        sys.path.insert(0, str(ROOT / "tests"))
        from test_pipeline import tiny_pdf
        (self.d / "originals" / "Settlement_-_Rollover_Extension").write_bytes(tiny_pdf("Rollover extension agreed by the Riverton board"))
        text, how = textfill.extract(self.d / "originals" / "Settlement_-_Rollover_Extension")
        self.assertIn("Rollover extension agreed", text); self.assertIn("pdf", how)

    def test_small_screenshots_are_enlarged_before_ocr_when_pillow_is_there(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        sys.path.insert(0, str(ROOT / "connectors" / "tools" / "pdf-ocr"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("pdf_ocr_fetch", ROOT / "connectors" / "tools" / "pdf-ocr" / "fetch.py")
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        small = self.tmp / "s.png"; Image.new("RGB", (200, 50), "white").save(small)
        big = m.enlarged(small); self.addCleanup(lambda: big and big.unlink(missing_ok=True))
        with Image.open(big) as im:
            self.assertEqual(im.size, (600, 150))
        large = self.tmp / "l.png"; Image.new("RGB", (2000, 900), "white").save(large)
        self.assertIsNone(m.enlarged(large))

    def test_a_file_with_nothing_readable_is_tried_once(self):
        (self.d / "originals" / "rows.json").write_bytes(b"  ")
        state = {}
        textfill.run(self.con, self.case, limit=100, state=state)
        self.assertIn(f"{self.ev}/rows.json", state)
        again = textfill.run(self.con, self.case, limit=100, state=state)
        self.assertFalse([x for x in again["read"] + again["no_text"] if x.startswith(self.ev)])
        self.assertTrue(textfill.run(self.con, self.case, limit=100, state=state, redo={self.ev})["no_text"])

    def test_an_original_with_a_text_file_named_after_it_counts_as_read(self):
        ingest.add_text(self.con, self.case, self.ev, "contributions-ocr.txt", "already read text " * 20, tool="test")
        self.assertNotIn("contributions.csv", self.mine())

class ErrorPages(unittest.TestCase):
    def test_error_and_bot_check_pages_are_recognised_and_real_text_is_not(self):
        for t in ("HTTP ERROR 403 Forbidden URI: /statusview/sn1 STATUS: 403 MESSAGE: Forbidden SERVLET: appServlet",
                  "Just a moment... Enable JavaScript and cookies to continue", "429 Too Many Requests", "404 Not Found\nnginx",
                  "Access Denied You don't have permission to access this resource on this server. Reference #18.2",
                  "Attention Required! | Cloudflare Sorry, you have been blocked", "503 Service Temporarily Unavailable"):
            self.assertTrue(capture.error_page_reason(t), t)
        self.assertEqual(capture.error_page_reason("Minutes of the Riverton Water Board. " * 60 + " the link returned 404 Not Found"), "")
        self.assertEqual(capture.error_page_reason("A short memo from the Northwind Gazette."), "")
        self.assertIn("error page", capture.wall_reason("HTTP ERROR 403 Forbidden", "", 200, check_length=False))

    def test_the_filing_step_refuses_a_saved_web_page_that_is_an_error(self):
        import subprocess
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "text").mkdir(); (tmp / "text" / "p.txt").write_text("HTTP ERROR 403 Forbidden\nSTATUS: 403 MESSAGE: Forbidden")
        f = tmp / "page.pdf"; f.write_bytes(b"%PDF-1.4 stand-in")
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "file-evidence", capture_output=True, text=True,
                           input=json.dumps({"file": str(f), "work_dir": str(tmp), "source_url": "https://records.example.test/x"}))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("error page", p.stderr + p.stdout)

if __name__ == "__main__":
    unittest.main()
