import json, shutil, sys, tempfile, unittest, hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
from datastore import ingest, layout
from runner import run as runner
from test_pipeline import tiny_pdf

JOB = ROOT / "connectors" / "tools" / "ocr-existing"

@unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
class OcrExisting(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        items = layout.evidence_items_dir(self.case)
        self.item = items / "EV-9001-scan-without-text"
        (self.item / "originals").mkdir(parents=True)
        pdf = tiny_pdf("Example filing text that was never extracted from this original")
        (self.item / "originals" / "scan.pdf").write_bytes(pdf)
        (self.item / "chain-of-custody.md").write_text("# custody\n"); (self.item / "content.md").write_text("# c\n")
        h = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
        rows = [f"{rel},{h(self.item / rel)}" for rel in ("originals/scan.pdf", "chain-of-custody.md", "content.md")]
        (self.item / "manifest.csv").write_text("file,sha256\n" + "\n".join(rows) + "\n")
        ingest.build(self.case, self.case / "datastore" / "case.db")

    def test_adds_text_to_an_item_that_had_none_and_keeps_the_manifest_valid(self):
        before = (self.item / "originals" / "scan.pdf").read_bytes()
        r = runner.run_job(JOB, self.case, {})
        mine = [x for x in r["read"] if x.startswith("EV-9001/")]                    # the sample case's own unread files are read too
        self.assertEqual(len(mine), 1); self.assertTrue(mine[0].startswith("EV-9001/scan.pdf -> text/scan.txt"))
        self.assertIn("never extracted", next((self.item / "text").glob("*.txt")).read_text())
        self.assertEqual(ingest.verify_manifest(self.item), [])
        self.assertEqual((self.item / "originals" / "scan.pdf").read_bytes(), before)
        self.assertIn("tool-ocr-existing", (self.item / "chain-of-custody.md").read_text())
        again = runner.run_job(JOB, self.case, {})
        self.assertEqual((again["read"], again["waiting"]), ([], 0))      # read once, so not read every run

    def test_other_manifest_layouts_get_rows_in_their_own_format(self):
        h = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
        (self.item / "manifest.csv").write_text(f"{h(self.item / 'originals/scan.pdf')} *originals/scan.pdf\n{h(self.item / 'chain-of-custody.md')} *chain-of-custody.md\n")
        runner.run_job(JOB, self.case, {})
        lines = (self.item / "manifest.csv").read_text().splitlines()
        self.assertEqual(len(lines), 3); self.assertTrue(lines[2].endswith(" *text/scan.txt"))
        self.assertIn(h(self.item / "chain-of-custody.md"), lines[1])
        (self.item / "manifest.csv").write_text("something else entirely\n")
        (self.item / "text" / "scan.txt").unlink(); (self.item / "text").rmdir()
        con = __import__("datastore.store", fromlist=["x"]).connect(self.case / "datastore" / "case.db")
        con.execute("DELETE FROM evidence_files WHERE ev_id='EV-9001' AND role='text'"); con.commit(); con.close()
        r = runner.run_job(JOB, self.case, {"redo": "EV-9001"})
        self.assertFalse([x for x in r["read"] if x.startswith("EV-9001/")]); self.assertIn("layout", [x for x in r["failed"] if x.startswith("EV-9001/")][0])                 # an unknown layout is left alone, and says so
        self.assertFalse((self.item / "text").exists())

if __name__ == "__main__":
    unittest.main()
