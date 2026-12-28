import json, shutil, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import claims, ingest, store
from ui.api import findings as api

class Edit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"; ingest.build(self.case, self.db)
        self.con = store.connect(self.db); self.addCleanup(self.con.close)
        self.who = self.con.execute("SELECT id, name FROM entities WHERE type='Person' LIMIT 1").fetchone()
        self.routes = {}; self.ctx = SimpleNamespace(case_dir=self.case)
        api.register(SimpleNamespace(add=lambda m, p, f: self.routes.__setitem__((m, p), f)), self.ctx)
        self.id = self.call("POST", "/api/claims", {"claim": "The board met twice.", "subject_entity_id": ""})[1]["id"]
    def call(self, method, path, body=None):
        import re
        for (m, p), f in self.routes.items():
            mt = re.fullmatch(p, path)
            if m == method and mt: return f(self.ctx, mt, body, {})
    def put(self, **b): return self.call("PUT", f"/api/claims/{self.id}", b)
    def row(self): return next(r for r in self.call("GET", "/api/claims")[1]["rows"] if r["id"] == self.id)
    def history(self): return self.call("GET", f"/api/claims/{self.id}/history")[1]["rows"]

    def test_everything_can_be_changed_and_what_it_said_is_kept(self):
        fid = store.new_id(); self.con.execute("INSERT INTO findings(id,issue,record_ref) VALUES (?,'late filing','t1')", (fid,)); self.con.commit()
        s, d = self.put(claim="The board met three times.", subject_entity_id=self.who[0], basis="minutes", result="three sets", source_evidence="EV-0001", status="supported", confidence="high", finding_ids=[fid])
        self.assertEqual((s, d["subject"]), (200, self.who[1])); r = self.row()
        self.assertEqual((r["claim"], r["subject"], r["status"], r["result"], len(r["findings"])), ("The board met three times.", self.who[1], "supported", "three sets", 1))
        c = self.history()[0]["changes"]
        self.assertEqual((c["claim"], c["about"], c["findings"]), (["The board met twice.", "The board met three times."], ["", self.who[1]], ["0 linked", "1 linked"]))
        self.put(claim="The board met three times."); self.assertEqual(len(self.history()), 1)                      # nothing changed: nothing recorded
        self.put(subject_entity_id=None); self.assertEqual((self.row()["subject"], self.row()["claim"]), (None, "The board met three times."))

    def test_bad_changes_are_refused_and_change_nothing(self):
        for b in ({"claim": " "}, {"claim": None}, {"status": "supported"}, {"status": "x"}, {"subject_entity_id": store.new_id()}, {"source_evidence": "my notes"}, {"basis": "x" * 4001}, {"claim": "ok", "finding_ids": ["nope"]}):
            self.assertEqual(self.put(**b)[0], 400, b)
        self.assertEqual((self.row()["claim"], self.history()), ("The board met twice.", []))
        self.assertEqual(self.call("POST", "/api/claims", {"claim": "x", "subject_entity_id": store.new_id()})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/claims/{store.new_id()}", {"claim": "x"})[0], 404)

    def test_an_imported_claim_can_be_edited_and_is_then_not_overwritten(self):
        f = self.tmp / "ledger.jsonl"; line = lambda t: json.dumps({"claim_id": "L1", "claim": t, "source": "", "command": "wc", "result": "3"})
        f.write_text(line("first")); claims.import_ledger(self.con, f)
        self.id = self.con.execute("SELECT id FROM claims WHERE ref='L1'").fetchone()[0]
        f.write_text(line("second")); claims.import_ledger(self.con, f); self.assertEqual(self.row()["claim"], "second")
        self.assertEqual(self.put(subject_entity_id=self.who[0])[0], 200)                                           # it is marked supported without evidence: its other fields can still change
        self.put(claim="mine"); f.write_text(line("third")); claims.import_ledger(self.con, f); self.assertEqual(self.row()["claim"], "mine")

if __name__ == "__main__":
    unittest.main()
