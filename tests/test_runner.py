import json, shutil, sqlite3, sys, tempfile, textwrap, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import run as runner

SAMPLE = ROOT / "examples" / "sample-case"
OH = ROOT / "connectors" / "oh" / "educator-core"
FIXTURE = str(OH / "fixtures" / "profile-ZZ0000011.json")

def make_connector(parent, sensitivity="normal", fetch_body=None, facts=None):
    d = Path(parent) / "conn"
    d.mkdir()
    facts = facts if facts is not None else [{"entity_type": "Person", "field": "role"}]
    (d / "connector.yaml").write_text(json.dumps({"id": "test-conn", "jurisdiction": "US-ZZ", "title": "t", "tier": "T3", "sensitivity": sensitivity,
        "fetch": "python3 fetch.py", "terms_note": "test", "emits": {"evidence": {"type": "document"}, "facts": facts}}))
    body = fetch_body or textwrap.dedent('''
        import json
        print(json.dumps({"evidence": {"title": "Test item", "originals": [{"filename": "a.txt", "text": "hello"}]},
                          "facts": [{"entity_type": "Person", "name": "Zed, Zoe", "field": "role", "value": "tester"}]}))''')
    (d / "fetch.py").write_text(body)
    return d

class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.case = self.tmp / "case"
        shutil.copytree(SAMPLE, self.case)
    def tearDown(self):
        shutil.rmtree(self.tmp)
    def q(self, sql, *p):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            return con.execute(sql, p).fetchall()
        finally:
            con.close()

    def test_ohio_connector_end_to_end(self):
        ingest.build(self.case, self.case / "datastore" / "case.db")
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        self.assertEqual(out["ev_id"], "EV-0004")
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        eid = self.q("SELECT entity_id FROM facts WHERE field='state_id' AND value='ZZ0000011'")[0][0]
        count = lambda f: self.q("SELECT COUNT(*) FROM facts WHERE entity_id=? AND field=?", eid, f)[0][0]
        self.assertEqual((count("credential"), count("assignment"), count("public_discipline")), (1, 2, 1))
        self.assertEqual(self.q("SELECT value FROM facts WHERE entity_id=? AND field='license_gap'", eid), [("2025",)])
        self.assertEqual({r[0] for r in self.q("SELECT DISTINCT source_evidence FROM facts WHERE entity_id=? AND field!='state_id'", eid)}, {"EV-0004"})
        self.assertEqual({r[0] for r in self.q("SELECT tier FROM facts WHERE entity_id=? AND field='credential'", eid)}, {"T1"})

    def test_ssn_dropped_birth_date_kept_for_deconfliction(self):
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        raw = (Path(out["folder"]) / "originals" / "profile-ZZ0000011.json").read_text()
        self.assertNotIn("XXX-XX-0000", raw)
        self.assertIn("BirthDate", raw)
        self.assertEqual(self.q("SELECT value FROM facts WHERE field='birth_date'"), [("1980-01-01",)])

    def test_rerun_adds_evidence_but_no_duplicate_people_or_facts(self):
        runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        before = [self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("entities", "facts")]
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        self.assertEqual(out["ev_id"], "EV-0005")
        self.assertEqual(before, [self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("entities", "facts")])

    def test_restricted_requires_opt_in(self):
        d = make_connector(self.tmp, sensitivity="restricted")
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})
        self.assertEqual(runner.run(d, self.case, {}, accept_restricted=True)["facts"], 1)

    def test_undeclared_fact_rejected(self):
        d = make_connector(self.tmp, facts=[{"entity_type": "Person", "field": "something_else"}])
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})
        self.assertFalse((self.case / "evidence" / "items" / "EV-0004-test-item").exists())

    def test_path_traversal_filename_rejected(self):
        body = 'import json\nprint(json.dumps({"evidence": {"title": "x", "originals": [{"filename": "../evil.txt", "text": "x"}]}}))'
        d = make_connector(self.tmp, fetch_body=body)
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})

    def test_connector_failure_writes_nothing(self):
        d = make_connector(self.tmp, fetch_body="import sys\nsys.exit(3)")
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})
        self.assertEqual(len(list((self.case / "evidence" / "items").glob("EV-*"))), 3)

if __name__ == "__main__":
    unittest.main()
