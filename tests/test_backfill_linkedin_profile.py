import io, shutil, sqlite3, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "tests"))
from datastore import ingest
import backfill_linkedin_profile as bf
from test_linkedin_profile import GROUPED, NAME

class Backfill(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        d = self.case / "investigation" / "evidence" / "items" / "EV-9001-profile"
        (d / "originals").mkdir(parents=True); (d / "text").mkdir()
        (d / "originals" / NAME).write_bytes(b"\x89PNG\r\n"); (d / "text" / (NAME + ".txt")).write_text(GROUPED)
        (self.case / "datastore").mkdir(exist_ok=True); ingest.build(self.case, self.case / "datastore" / "case.db")
        self.db = self.case / "datastore" / "case.db"

    def count(self):
        con = sqlite3.connect(self.db)
        try:
            return con.execute("SELECT COUNT(*) FROM facts WHERE field='employment' AND source_evidence='EV-9001'").fetchone()[0]
        finally:
            con.close()

    def run_main(self, *a):
        out = io.StringIO()
        with redirect_stdout(out):
            n = bf.main([str(self.case), *a])
        return n, out.getvalue()

    def test_dry_run_changes_nothing_and_lists_the_facts(self):
        n, out = self.run_main("--dry-run")
        self.assertEqual(n, 1); self.assertIn("Executive Director of Operations", out)
        self.assertEqual(self.count(), 0)
        self.assertFalse(list((self.case / "datastore").glob("case.db.pre-linkedin-backfill-*")))

    def test_loads_facts_onto_the_item_backs_up_first_and_is_idempotent(self):
        self.run_main()
        self.assertEqual(self.count(), 4)
        self.assertEqual(len(list((self.case / "datastore").glob("case.db.pre-linkedin-backfill-*"))), 1)
        _, out = self.run_main()
        self.assertIn("0 new fact(s) added", out); self.assertEqual(self.count(), 4)

    def test_only_named_items_and_non_profiles_are_skipped(self):
        self.assertEqual(self.run_main("--dry-run", "EV-0001")[0], 0)

if __name__ == "__main__":
    unittest.main()
