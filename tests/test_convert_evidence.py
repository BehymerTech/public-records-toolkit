import io, shutil, sqlite3, sys, tempfile, unittest, zipfile
from contextlib import redirect_stdout
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import ingest, layout, store
import convert_evidence as cv

class Convert(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.items = sorted(layout.evidence_items_dir(self.case).glob("EV-*"))
        self.db = lambda: sqlite3.connect(self.case / "datastore" / "case.db")

    def run_cv(self, *a):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cv.main(["convert_evidence.py", str(self.case), *a])
        return rc, buf.getvalue()

    def test_dry_run_changes_nothing(self):
        before = sorted(p.relative_to(self.case).as_posix() for p in self.case.rglob("*"))
        rc, out = self.run_cv("--dry-run")
        self.assertEqual(rc, 0); self.assertIn("would be converted", out)
        self.assertEqual(before, sorted(p.relative_to(self.case).as_posix() for p in self.case.rglob("*")))

    def test_conversion_moves_the_record_into_the_database_and_keeps_the_originals(self):
        d = self.items[0]; ev = d.name[:7]
        con = self.db(); title, content, tier = con.execute("SELECT title, content_md, tier FROM evidence WHERE ev_id=?", (ev,)).fetchone(); con.close()
        originals = {p.name: p.read_bytes() for p in (d / "originals").glob("*")}
        rc, out = self.run_cv()
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["originals"])                           # nothing on disk but the originals
        self.assertEqual({p.name: p.read_bytes() for p in (d / "originals").glob("*")}, originals)
        con = self.db()
        self.assertEqual(con.execute("SELECT title, content_md, tier FROM evidence WHERE ev_id=?", (ev,)).fetchone(), (title, content, tier))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM evidence_files WHERE ev_id=? AND role='metadata'", (ev,)).fetchone()[0], 0)
        self.assertTrue(con.execute("SELECT 1 FROM evidence_events WHERE ev_id=? AND action='converted'", (ev,)).fetchone())
        self.assertEqual(ingest.verify_manifest(d), [])
        zips = list((self.case / "datastore").glob("legacy-evidence-files-*.zip"))
        self.assertEqual(len(zips), 1)
        names = zipfile.ZipFile(zips[0]).namelist()
        self.assertTrue(any(n.endswith(f"{d.name}/manifest.csv") for n in names)); self.assertTrue(any(n.endswith(f"{d.name}/source.json") for n in names))
        self.assertTrue(list((self.case / "datastore").glob("case.db.pre-evidence-convert-*")))
        con.close()

    def test_running_it_again_finds_nothing_and_a_mismatching_item_is_skipped(self):
        d = self.items[1]; (d / "originals" / next(p.name for p in (d / "originals").glob("*"))).write_bytes(b"tampered")
        rc, out = self.run_cv()
        self.assertIn("skipped", out); self.assertTrue((d / "manifest.csv").exists())                   # left exactly as found
        self.assertIn("0 item(s) converted, 1 skipped", self.run_cv()[1])
        rc, out = self.run_cv(self.items[0].name[:7]); self.assertIn("no older evidence items", out)

if __name__ == "__main__":
    unittest.main()
