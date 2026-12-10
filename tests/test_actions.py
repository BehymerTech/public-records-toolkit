import shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import actions, store

class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.con = store.connect(self.tmp / "t.db")
        self.md = ROOT / "examples" / "sample-case" / "tracker.md"
    def tearDown(self):
        self.con.close(); shutil.rmtree(self.tmp)
    def status(self):
        return dict(self.con.execute("SELECT ref, status FROM actions").fetchall())

    def test_import_and_heuristic_statuses(self):
        self.assertEqual(actions.import_tracker(self.con, self.md), 5)
        self.assertEqual(self.status(), {"1": "complete", "2": "pending", "3": "pending", "D1": "new", "F1": "new"})
        kinds = dict(self.con.execute("SELECT ref, kind FROM actions").fetchall())
        self.assertEqual((kinds["1"], kinds["D1"], kinds["F1"]), ("records_request", "draft", "follow_up"))
        self.assertEqual(self.con.execute("SELECT sent_date FROM actions WHERE ref='1'").fetchone()[0], "2025-03-03")
        self.assertEqual(self.con.execute("SELECT status_basis FROM actions WHERE ref='1'").fetchone()[0], "heuristic")

    def test_recipients_become_business_entities_once(self):
        actions.import_tracker(self.con, self.md)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM entities WHERE type='Business' AND name='Riverbend Water Board'").fetchone()[0], 1)

    def test_reimport_is_idempotent_and_keeps_manual_status(self):
        actions.import_tracker(self.con, self.md)
        self.assertEqual(actions.set_status(self.con, "2", "complete"), 1)
        actions.import_tracker(self.con, self.md)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM actions").fetchone()[0], 5)
        self.assertEqual(self.status()["2"], "complete")
        self.assertEqual(self.con.execute("SELECT status_basis FROM actions WHERE ref='2'").fetchone()[0], "manual")

    def test_bad_status_rejected(self):
        with self.assertRaises(ValueError):
            actions.set_status(self.con, "1", "done")

if __name__ == "__main__":
    unittest.main()
