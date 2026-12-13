import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import bizflow, enrich, ingest, store

LIST = (b"990001234|HARBOR NOTE CLUB ||1831 EXAMPLEWOOD DR|RIVERTON|OH|45406-3906|US|03|15-MAY-2022|08-AUG-2022|\n"
        b"111111111|OLD GROUP INC||2 ELM|ERIE|PA|16501|US|07|15-JUL-2020|10-AUG-2020|01-SEP-2021\n")
get = lambda cache: (LIST, "Tue, 08 Dec 2026 10:24:22 GMT", "downloaded in a test")

class FakeApi:
    def get(self, path, params=None):
        if path.endswith("/200097189"):
            return {"data": {"ein": "200097189", "name": "MOZILLA FOUNDATION"}}
        if "/search/" in path and "Listed" in path:
            return {"data": [{"ein": "991111111", "name": "LISTED GOOD CLUB INC", "ntee_cd": "A68", "ruling": 202001, "status": 1, "subsection": 3, "state": "OH", "street": "1 A ST", "city": "X", "zip": "45402"}]}
        return {"data": []}

class Biz(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.con = store.connect(self.case / "datastore" / "case.db")
        self.con.execute("DELETE FROM entities WHERE type='Business'"); self.con.commit()
    def tearDown(self):
        self.con.close(); shutil.rmtree(self.tmp)

    def test_a_revoked_business_gets_one_task_with_facts_and_a_finding_and_is_not_rechecked(self):
        b = store.named(self.con, "Business", "Harbor Note Club Inc."); store.named(self.con, "Business", "Plain Plumbing LLC"); self.con.commit()
        r = bizflow.auto(self.con, self.case, download=get, api=FakeApi())
        self.assertEqual((r["ran"], r["matched"]), (2, 1))
        task = self.con.execute("SELECT id, ref, title FROM actions WHERE loaded_from='business-workflow'").fetchall()
        self.assertEqual(len(task), 1); self.assertTrue(task[0][1].startswith("BIZ-")); self.assertIn("revoked", task[0][2])
        kinds = [(k, json.loads(p)) for k, p in self.con.execute("SELECT kind, payload FROM ai_enrichments WHERE action_id=?", (task[0][0],))]
        self.assertIn("tax-exempt-status", [p.get("category") for k, p in kinds if k == "finding"])
        self.assertIn(("irs_revocation_date", "2022-05-15"), [(p["field"], p["value"]) for k, p in kinds if k == "fact"])
        # every proposal's quote is exact text of its evidence, so it verifies when processed (findings always wait for a person)
        ev = self.con.execute("SELECT text_md FROM evidence_files WHERE ev_id=(SELECT source_evidence FROM actions WHERE id=?) AND role='text'", (task[0][0],)).fetchone()[0]
        for q, in self.con.execute("SELECT quote FROM ai_enrichments WHERE action_id=?", (task[0][0],)):
            self.assertIn(q, ev)
        self.assertEqual(bizflow.auto(self.con, self.case, download=get, api=FakeApi())["ran"], 0)             # not repeated

    def test_the_ein_the_case_holds_beats_a_name_and_a_reinstated_organization_is_not_a_revocation_finding(self):
        b = store.named(self.con, "Business", "Some Different Name"); store.add_fact(self.con, b, "ein", "11-1111111"); self.con.commit()
        r = bizflow.run(self.con, self.case, b, download=get, api=FakeApi())
        self.assertEqual(r["status"], "listed")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE action_id=? AND kind='finding'", (r["action_id"],)).fetchone()[0], 0)

    def test_a_listed_nonprofit_is_proposed_as_facts_only_and_a_state_mismatch_is_not_a_match(self):
        listed = store.named(self.con, "Business", "Listed Good Club"); self.con.commit()
        r = bizflow.run(self.con, self.case, listed, download=get, api=FakeApi())
        self.assertEqual(r["status"], "listed")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE action_id=? AND kind='finding'", (r["action_id"],)).fetchone()[0], 0)
        other = store.named(self.con, "Business", "Old Group"); store.add_fact(self.con, other, "address", "9 Elm St, Columbus, OH 43215"); self.con.commit()
        self.assertEqual(bizflow.run(self.con, self.case, other, download=get, api=FakeApi())["status"], "none")        # same name on the list, but in Pennsylvania

    def test_when_no_list_can_be_read_nothing_is_recorded_and_it_is_tried_again(self):
        store.named(self.con, "Business", "Anything Inc"); self.con.commit()
        def down(cache): raise OSError("offline")
        r = bizflow.auto(self.con, self.case, download=down, api=FakeApi())
        self.assertIn("problem", r); self.assertEqual(self.con.execute("SELECT COUNT(*) FROM business_workflow").fetchone()[0], 0)

    def test_name_comparison_ignores_endings_and_punctuation(self):
        self.assertEqual(bizflow.core("Harbor Note Club, Inc."), bizflow.core("HARBOR NOTE CLUB "))
        self.assertNotEqual(bizflow.core("Harbor Note Club"), bizflow.core("Harbor Note Foundation"))

if __name__ == "__main__":
    unittest.main()
