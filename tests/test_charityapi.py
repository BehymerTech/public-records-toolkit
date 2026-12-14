import copy, json, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store
from runner import run as runner
import importlib.util
_spec = importlib.util.spec_from_file_location("charityapi_fetch", ROOT / "connectors" / "us" / "charityapi" / "fetch.py")
ca = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(ca)

CA = ROOT / "connectors" / "us" / "charityapi"
IRS = ROOT / "connectors" / "us" / "irs-eo-bmf"
FX = CA / "fixtures" / "charityapi.json"

class CharityApi(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
    def tearDown(self):
        shutil.rmtree(self.tmp)
    def q(self, sql, *p):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try: return con.execute(sql, p).fetchall()
        finally: con.close()
    def run_(self, **kw):
        return runner.run(CA, self.case, {"terms": "harbor note club", "state": "oh", "fixture": str(FX), **kw})

    def test_a_new_organization_is_filed_then_the_same_answer_files_nothing(self):
        first = self.run_()
        self.assertTrue(first["ev_id"]); self.assertGreater(first["facts"], 5)
        self.assertEqual(self.q("SELECT value FROM facts WHERE field='ein'")[0][0], "991234567")
        again = self.run_()
        self.assertTrue(again.get("unchanged")); self.assertEqual(again["ev_id"], "")              # identical to the case: nothing for Triage
        self.assertIn("harbor note club: 1 result", again["summary"])

    def test_a_difference_from_the_record_is_filed_and_listed(self):
        self.run_()
        fx = json.loads(FX.read_text()); fx["search"]["harbor note club"][0]["street"] = "99 ELM ST"; fx["search"]["harbor note club"][0]["asset_amt"] = 9000
        p = self.tmp / "changed.json"; p.write_text(json.dumps(fx))
        out = runner.run(CA, self.case, {"terms": "harbor note club", "fixture": str(p)})
        self.assertTrue(out["ev_id"])
        md = self.q("SELECT content_md FROM evidence WHERE ev_id=?", out["ev_id"])[0][0]
        self.assertIn("address: was 1 N MAIN ST", md); self.assertIn("assets: was 5000, now 9000", md)
        self.assertEqual(self.q("SELECT COUNT(*) FROM entities WHERE type='Business' AND name='HARBOR NOTE CLUB INC'")[0][0], 1)   # matched by EIN, not duplicated

    def test_a_broad_name_search_records_only_the_organization_named_or_an_ein_asked_for(self):
        out = runner.run(CA, self.case, {"terms": "st peter", "fixture": str(FX)})
        biz = lambda: {r[0] for r in self.q("SELECT name FROM entities WHERE type='Business' AND name LIKE '%PETER%'")}
        self.assertEqual(biz(), {"The St. Peter Foundation, Inc."})                                # its own name is the term; the Baptist church only contains it
        md = self.q("SELECT content_md FROM evidence WHERE ev_id=?", out["ev_id"])[0][0]
        self.assertIn("## Listed, not recorded", md); self.assertIn("ST PETERS EXAMPLE CHURCH (EIN 99-1111111)", md)
        runner.run(CA, self.case, {"terms": "st peter", "eins": "99-1111111", "fixture": str(FX)})
        self.assertEqual(biz(), {"The St. Peter Foundation, Inc.", "ST PETERS EXAMPLE CHURCH"})  # asked for by EIN

    def test_the_name_rule_is_the_same_as_the_irs_file_connectors(self):
        spec = importlib.util.spec_from_file_location("bmf_fetch", IRS / "fetch.py"); bmf = importlib.util.module_from_spec(spec); spec.loader.exec_module(bmf)
        self.assertEqual(ca.GENERIC, bmf.GENERIC)
        for n in ("The Harbor Note Club, Inc.", "ST PETERS EXAMPLE CHURCH", "Echoes of Brass Foundation", "K J BR 417 ST PETER & PAUL SOC"):
            self.assertEqual(ca.core(n), bmf.core(n))

    def test_no_results_files_nothing_and_says_so(self):
        out = runner.run(CA, self.case, {"terms": "nothing here", "fixture": str(FX)})
        self.assertTrue(out["unchanged"]); self.assertIn("No matching records", out["summary"])

    def test_an_ein_that_is_no_longer_listed_is_reported_when_the_case_holds_it(self):
        con = store.connect(self.case / "datastore" / "case.db")
        b = store.named(con, "Business", "OLD GROUP"); store.add_fact(con, b, "ein", "990000001"); con.commit(); con.close()
        out = runner.run(CA, self.case, {"eins": "99-0000001", "fixture": str(FX)})
        self.assertTrue(out["ev_id"]); self.assertIn("No longer listed", self.q("SELECT content_md FROM evidence WHERE ev_id=?", out["ev_id"])[0][0])

    def test_the_mozilla_check_stops_a_run_whose_answer_is_wrong(self):
        fx = json.loads(FX.read_text()); fx["canary"] = {"ein": "200097189", "name": "TOTALLY BOGUS ORG"}
        p = self.tmp / "bad.json"; p.write_text(json.dumps(fx))
        with self.assertRaises(runner.ConnectorError) as c:
            runner.run(CA, self.case, {"terms": "harbor note club", "fixture": str(p)})
        self.assertIn("Mozilla Foundation", str(c.exception))

    def test_a_test_key_and_a_missing_key_are_refused_before_any_request(self):
        for env, msg in (({"CHARITYAPI_KEY": "test-abc"}, "made-up data"), ({}, "no CharityAPI key")):
            r = subprocess.run([sys.executable, str(CA / "fetch.py")], input=json.dumps({"terms": "abc club"}), capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", **env})
            self.assertNotEqual(r.returncode, 0); self.assertIn(msg, r.stderr)

    def test_it_declares_the_same_facts_as_the_irs_file_connector_so_either_can_be_used(self):
        import yaml
        facts = lambda d: {(f["entity_type"], f["field"]) for f in yaml.safe_load((d / "connector.yaml").read_text())["emits"]["facts"]}
        self.assertEqual(facts(CA), facts(IRS))
        self.assertEqual(ca.normalize({"ein": "12-3456789", "status": 1, "subsection": 3, "ruling": 201602, "street": "1 A ST", "city": "X", "state": "OH", "zip": "45402", "name": " A  B "})
                         ["irs_status"], "01")

    def test_the_documented_request_shape(self):
        seen = {}
        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{"data": []}'
        def fake(req, timeout=0):
            seen["url"], seen["key"] = req.full_url, req.get_header("Apikey"); return R()
        old = ca.urllib.request.urlopen; ca.urllib.request.urlopen = fake
        try:
            ca.Api("live-k").get("/api/organizations/search/harbor%20note", {"state": "OH"})
        finally:
            ca.urllib.request.urlopen = old
        self.assertEqual(seen, {"url": "https://api.charityapi.org/api/organizations/search/harbor%20note?state=OH", "key": "live-k"})

if __name__ == "__main__":
    unittest.main()
