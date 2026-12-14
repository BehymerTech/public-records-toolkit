"""A click in the UI must not fail with "database is locked" while background work runs: the background refresh must not hold the write lock
for long (no slow lookups, no network waits inside an open write), and a UI write waits for another writer instead of giving up after 5 seconds."""
import shutil, sqlite3, sys, tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import addrflow, bizflow, employment, store
from ui.api import _db


class Locking(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "config").mkdir(); (self.tmp / "datastore").mkdir()
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)

    def test_the_link_between_two_records_is_found_by_both_ends(self):
        plan = " ".join(r[3] for r in self.con.execute("EXPLAIN QUERY PLAN SELECT id FROM links WHERE a_entity_id='p' AND b_entity_id='o' AND note='n'"))
        self.assertIn("idx_links_ab", plan)

    def test_the_network_checks_run_with_nothing_locked(self):
        store.person(self.con, "Ann Example")                           # an open write before the refresh, as after a connector run
        self.assertTrue(self.con.in_transaction)
        seen = {}
        orig = (addrflow.auto, bizflow.auto)
        def check(name):
            def auto(con, case_dir, *a, **k):
                seen[name] = con.in_transaction; return {}
            return auto
        addrflow.auto, bizflow.auto = check("address"), check("business")
        try:
            employment.refresh_and_tag(self.con, self.tmp)
        finally:
            addrflow.auto, bizflow.auto = orig
        self.assertEqual(seen, {"address": False, "business": False})

    def test_a_ui_write_waits_for_another_writer(self):
        self.con.commit()
        other = sqlite3.connect(self.tmp / "datastore" / "case.db", check_same_thread=False)
        other.execute("BEGIN IMMEDIATE")                                 # another writer holds the lock for longer than SQLite's default 5 s wait
        threading.Thread(target=lambda: (time.sleep(6), other.rollback(), other.close()), daemon=True).start()
        con = _db.rw(SimpleNamespace(case_dir=self.tmp))
        try:
            t = time.time()
            con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES ('c1','action','x','hi','me','2026-12-14','')")
            con.commit()
            self.assertGreater(time.time() - t, 5)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
