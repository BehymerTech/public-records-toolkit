import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import run as runner

CL, RD, IRS = (ROOT / "connectors" / "us" / n for n in ("courtlistener", "rdap", "irs-eo-bmf"))

class RecordConnectors(unittest.TestCase):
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

    def test_courtlistener_saves_hits_and_records_no_person_facts(self):
        before = self.q("SELECT COUNT(*) FROM facts")[0][0]
        out = runner.run(CL, self.case, {"query": '"Jane Roe"', "fixture": str(CL / "fixtures" / "search.json")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        self.assertEqual(self.q("SELECT COUNT(*) FROM facts")[0][0], before)                  # a name hit is not an identification
        saved = json.loads(next(Path(out["folder"], "originals").glob("results-*.json")).read_text())
        self.assertEqual((saved["provider"], saved["mode"], len(saved["results"])), ("courtlistener", "dockets", 2))
        r0 = saved["results"][0]
        self.assertEqual(r0["title"], "Example Holdings v. Jane Roe")
        self.assertEqual(r0["summary"], "Example District Court | docket 1:20-cv-00001 | filed 2020-02-03 | nature Contract | parties: Example Holdings, Jane Roe")
        self.assertEqual(r0["url"], "https://www.courtlistener.com/docket/1/example-holdings-v-roe/")
        self.assertNotIn("opinions", r0["raw_json"]); self.assertEqual(r0["raw_json"]["total_count"], 2)
        self.assertEqual(saved["results"][1]["summary"], "Bankr. Example | docket 20-12345 | filed 2020-05-06 | terminated 2021-01-02")

    def test_courtlistener_refuses_unknown_mode_and_empty_query(self):
        for bad in ({"query": "x", "mode": "nope"}, {"query": " "}):
            with self.assertRaises(Exception):
                runner.run(CL, self.case, {**bad, "fixture": str(CL / "fixtures" / "search.json")})

    def test_rdap_summary_matches_the_earlier_provider(self):
        out = runner.run(RD, self.case, {"target": "Example-Club.org", "fixture": str(RD / "fixtures" / "domain.json")})
        md = (Path(out["folder"]) / "content.md").read_text()
        for line in ("ldhName: EXAMPLE-CLUB.ORG", "registration: 2023-02-27T18:26:35Z", "expiration: 2031-02-27T18:26:35Z", "status: client transfer prohibited",
                     "registrar: Example Registrar Ltd.", "nameservers: NS1.EXAMPLE.NET, NS2.EXAMPLE.NET"):
            self.assertIn(line, md)
        self.assertTrue(list(Path(out["folder"], "originals").glob("rdap-example-club.org.json")))

    def test_irs_matches_name_and_care_of_and_records_businesses(self):
        out = runner.run(IRS, self.case, {"state": "zz", "terms": "example club, sample foundation", "fixture": str(IRS / "fixtures" / "eo_zz.csv")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        names = {r[0] for r in self.q("SELECT name FROM entities WHERE type='Business' AND name IN ('SAMPLE FOUNDATION','UNRELATED GARDEN SOCIETY','NOBODY IN PARTICULAR','EXAMPLE COMMUNITY CLUB INC')")}
        self.assertEqual(names, {"SAMPLE FOUNDATION", "UNRELATED GARDEN SOCIETY"})            # the second matched on the care-of line, the fourth did not match
        v = lambda f: self.q("SELECT value FROM facts WHERE field=? AND entity_id=(SELECT id FROM entities WHERE name='SAMPLE FOUNDATION')", f)
        self.assertEqual((v("ein"), v("ntee_code"), v("irs_income_amount"), v("address")), ([("990000002",)], [("T20",)], [("12000",)], [("2 TEST RD, TESTTOWN, ZZ 00002",)]))
        self.assertEqual(v("irs_revenue_amount"), [])                                           # blank values are not recorded

if __name__ == "__main__":
    unittest.main()
