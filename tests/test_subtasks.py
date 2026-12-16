"""Sub-tasks: a task tracked under another (actions.parent_id)."""
import shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import store, triage

def add(con, ref, status="pending", loaded_from="t"):
    con.execute("INSERT INTO actions(id,ref,kind,title,status,loaded_from) VALUES (?,?,?,?,?,?)", (f"id-{ref}-{loaded_from}", ref, "records_request", "Task " + ref, status, loaded_from))
    return f"id-{ref}-{loaded_from}"

class SubTasks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)
        self.p, self.a, self.b = add(self.con, "P", "with_agency"), add(self.con, "1"), add(self.con, "2")

    def parent(self, i):
        return self.con.execute("SELECT parent_id FROM actions WHERE id=?", (i,)).fetchone()[0]

    def notes(self, i):
        return [r[0] for r in self.con.execute("SELECT summary FROM action_events WHERE action_id=? ORDER BY rowid", (i,))]

    def test_set_move_and_clear_with_history_on_both(self):
        self.assertTrue(triage.set_parent(self.con, self.a, self.p, "joe"))
        self.assertEqual(self.parent(self.a), self.p)
        self.assertEqual(self.notes(self.a), ["Tracked under P"])
        self.assertEqual(self.notes(self.p), ["Sub-task added: 1"])
        triage.set_parent(self.con, self.a, self.b, "joe")                    # moved: both old and new parents' histories say so
        self.assertIn("Sub-task 1 taken out", self.notes(self.p))
        self.assertEqual(self.notes(self.a)[-2:], ["Taken out of P", "Tracked under 2"])
        triage.set_parent(self.con, self.a, "", "joe")
        self.assertIsNone(self.parent(self.a))
        self.assertFalse(triage.set_parent(self.con, "nope", self.p))

    def test_no_loops(self):
        triage.set_parent(self.con, self.a, self.p); triage.set_parent(self.con, self.b, self.a)
        with self.assertRaises(ValueError):
            triage.set_parent(self.con, self.p, self.b)                        # P > 1 > 2: 2 cannot become P's parent
        with self.assertRaises(ValueError):
            triage.set_parent(self.con, self.a, self.a)
        with self.assertRaises(ValueError):
            triage.set_parent(self.con, self.a, "missing")

    def test_find_task_by_ref_and_ambiguity(self):
        self.assertEqual(triage.find_task(self.con, "P"), self.p)
        self.assertEqual(triage.find_task(self.con, self.a), self.a)
        self.assertIsNone(triage.find_task(self.con, ""))
        add(self.con, "1", loaded_from="other")
        with self.assertRaises(ValueError):
            triage.find_task(self.con, "1")
        with self.assertRaises(ValueError):
            triage.find_task(self.con, "zzz")

    def test_deleting_a_parent_frees_its_sub_tasks(self):
        triage.set_parent(self.con, self.a, self.p); self.con.commit()
        self.con.execute("DELETE FROM action_events WHERE action_id=?", (self.p,))
        self.con.execute("DELETE FROM actions WHERE id=?", (self.p,))
        self.assertIsNone(self.parent(self.a))

    def test_older_database_gains_the_column(self):
        db = self.tmp / "old.db"
        raw = sqlite3.connect(db)
        raw.execute("CREATE TABLE actions (id TEXT PRIMARY KEY, ref TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('new','pending','complete')), updated TEXT, loaded_from TEXT NOT NULL DEFAULT '', UNIQUE (loaded_from, ref))")
        raw.execute("INSERT INTO actions(id,ref,kind,title,status) VALUES ('x','1','outreach','t','pending')"); raw.commit(); raw.close()
        con = store.connect(db)
        try:
            self.assertIn("parent_id", [r[1] for r in con.execute("PRAGMA table_info(actions)")])
            self.assertTrue(con.execute("SELECT 1 FROM sqlite_master WHERE name='idx_actions_parent'").fetchone())
            add(con, "P"); triage.set_parent(con, "x", "id-P-t")
            self.assertEqual(con.execute("SELECT parent_id FROM actions WHERE id='x'").fetchone()[0], "id-P-t")
        finally:
            con.close()

if __name__ == "__main__":
    unittest.main()
