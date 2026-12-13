"""Triage: the queue (every task waiting on an investigator, assigned or not) is told apart from 'mine to do' (assigned to the signed-in person)."""
import shutil, sys, tempfile, types, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store, aiqueue
from ui import who
from ui.api import actions as actions_api

class Queue(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        con = store.connect(case / "datastore" / "case.db")
        self.ids = [aiqueue.add_task(con, f"Task {i}", "Do it", ref=f"Q-{i}") for i in range(3)]
        for i in self.ids:                                                             # human tasks: waiting on an investigator
            con.execute("UPDATE actions SET ai_class='human', ai_class_basis='manual', ai_state='' WHERE id=?", (i,))
        con.execute("UPDATE actions SET assignee='alex' WHERE id=?", (self.ids[0],))
        con.execute("UPDATE actions SET assignee='sam' WHERE id=?", (self.ids[1],))
        con.commit(); con.close()
        self.routes = {}
        class R:
            def add(s, m, pat, fn): self.routes[(m, pat)] = fn
        self.ctx = types.SimpleNamespace(case_dir=case, db_path=case / "datastore" / "case.db")
        actions_api.register(R(), self.ctx)
        who.set({"username": "alex", "display": "Alex", "role": "admin"}); self.addCleanup(who.set, None)

    def get(self, **q):
        fn = next(f for (m, p), f in self.routes.items() if m == "GET" and p == r"/api/actions")
        return fn(self.ctx, None, None, q)[1]

    def test_queue_counts_everything_waiting_and_mine_only_what_is_assigned_to_me(self):
        d = self.get()
        mine = [r for r in d["rows"] if r["ref"].startswith("Q-")]
        self.assertEqual(len(mine), 3)                                                 # the default list includes unassigned and other people's tasks
        self.assertGreaterEqual(d["tiles"]["queue"], 3); self.assertGreaterEqual(d["tiles"]["unassigned"], 1)
        self.assertEqual(d["tiles"]["mine"], 1)
        refs = lambda **q: sorted(r["ref"] for r in self.get(**q)["rows"] if r["ref"].startswith("Q-"))
        self.assertEqual(refs(owner="you", assignee="me"), ["Q-0"])
        self.assertEqual(refs(owner="you", assignee="me,none"), ["Q-0", "Q-2"])
        self.assertEqual(refs(owner="you"), ["Q-0", "Q-1", "Q-2"])

if __name__ == "__main__":
    unittest.main()
