import io, json, shutil, sqlite3, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import store
import merge_duplicates as md

class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = self.tmp / "datastore" / "case.db"
        con = store.connect(self.db)
        for n in ("Angela L. Shelton", "Angela Shelton", "Monique Frisby-Williams", "Monique Williams"):
            store.add_entity(con, "Person", n)
        con.commit(); con.close()

    def run_cli(self, *a):
        out = io.StringIO()
        with redirect_stdout(out):
            md.main([str(self.tmp), *a])
        return json.loads(out.getvalue())

    def count(self):
        con = sqlite3.connect(self.db)
        try: return con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        finally: con.close()

    def test_dry_run_then_real_run_backs_up_merges_only_the_sure_pair_and_tags_the_rest(self):
        r = self.run_cli("--dry-run")
        self.assertEqual((len(r["merged"]), self.count()), (1, 4)); self.assertFalse(list((self.tmp / "datastore").glob("*pre-duplicate-merge*")))
        self.run_cli()
        self.assertEqual(self.count(), 3); self.assertEqual(len(list((self.tmp / "datastore").glob("case.db.pre-duplicate-merge-*"))), 1)
        con = sqlite3.connect(self.db)
        try:
            tagged = sorted(r[0] for r in con.execute("SELECT e.name FROM entity_tags t JOIN entities e ON e.id=t.entity_id WHERE t.tag_id='duplicate'"))
            self.assertEqual(tagged, ["Monique Frisby-Williams", "Monique Williams"])
            self.assertEqual(con.execute("SELECT how FROM merges").fetchone()[0], "auto-duplicate")
        finally:
            con.close()

if __name__ == "__main__":
    unittest.main()
