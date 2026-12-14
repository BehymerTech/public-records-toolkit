import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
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

    def test_courtlistener_several_searches_make_one_evidence_item_with_a_section_and_file_each(self):
        qs = '"Jane Roe"\nopinions: "Example Holdings"; Roe J\n"Jane Roe"'               # a repeated line is searched once; a line may carry its own mode
        out = runner.run(CL, self.case, {"queries": qs, "fixture": str(CL / "fixtures" / "search.json")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        files = sorted(p.name for p in Path(out["folder"], "originals").glob("results-*.json"))
        self.assertEqual(len(files), 3)
        modes = sorted(json.loads(Path(out["folder"], "originals", f).read_text())["mode"] for f in files)
        self.assertEqual(modes, ["dockets", "dockets", "opinions"])
        md = evhelp.read(out["folder"], "content.md")
        self.assertEqual(md.count("\n## "), 3)
        self.assertIn("3 searches", md)
        with self.assertRaises(Exception):
            runner.run(CL, self.case, {"queries": "\n".join(f"q{i}" for i in range(21)), "fixture": str(CL / "fixtures" / "search.json")})

    def test_courtlistener_refuses_unknown_mode_and_empty_query(self):
        for bad in ({"query": "x", "mode": "nope"}, {"query": " "}):
            with self.assertRaises(Exception):
                runner.run(CL, self.case, {**bad, "fixture": str(CL / "fixtures" / "search.json")})

    def test_rdap_summary_matches_the_earlier_provider(self):
        out = runner.run(RD, self.case, {"target": "Example-Club.org", "fixture": str(RD / "fixtures" / "domain.json")})
        md = evhelp.read(out["folder"], "content.md")
        for line in ("ldhName: EXAMPLE-CLUB.ORG", "registration: 2023-02-27T18:26:35Z", "expiration: 2031-02-27T18:26:35Z", "status: client transfer prohibited",
                     "registrar: Example Registrar Ltd.", "nameservers: NS1.EXAMPLE.NET, NS2.EXAMPLE.NET"):
            self.assertIn(line, md)
        self.assertTrue(list(Path(out["folder"], "originals").glob("rdap-example-club.org.json")))

    def test_rdap_several_targets_make_one_item_and_a_failure_is_listed_not_fatal(self):
        fx = str(RD / "fixtures" / "domain.json")
        out = runner.run(RD, self.case, {"targets": "Example-Club.org\nexample-two.org, example-club.org", "fixture": fx})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        md = evhelp.read(out["folder"], "content.md")
        self.assertIn("2 registration records", md); self.assertEqual(md.count("\n## "), 2)
        self.assertEqual(sorted(p.name for p in Path(out["folder"], "originals").glob("rdap-*.json")), ["rdap-example-club.org.json", "rdap-example-two.org.json"])
        with self.assertRaises(Exception):
            runner.run(RD, self.case, {"targets": "\n".join(f"d{i}.org" for i in range(31)), "fixture": fx})

    def test_census_geocoder_records_standard_form_on_the_address_and_merges_variants(self):
        GC = ROOT / "connectors" / "us" / "census-geocoder"
        out = runner.run(GC, self.case, {"addresses": "1 Example Street, Springfield\n1 EXAMPLE ST 00001", "fixture": str(GC / "fixtures" / "match.json")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        self.assertEqual(self.q("SELECT COUNT(*) FROM entities WHERE type='Address' AND name LIKE '1 Example%' OR name LIKE '1 EXAMPLE%'")[0][0], 1)   # one place, written two ways
        vals = {r[0]: r[1] for r in self.q("SELECT f.field, f.value FROM facts f JOIN entities e ON e.id=f.entity_id WHERE e.type='Address'")}
        self.assertEqual((vals["county"], vals["census_tract"]), ("Example County", "Census Tract 12"))
        with self.assertRaises(Exception):
            runner.run(GC, self.case, {"addresses": "\n".join(f"{i} A St" for i in range(1, 27)), "fixture": str(GC / "fixtures" / "match.json")})

    def test_irs_matches_name_and_care_of_and_records_businesses(self):
        out = runner.run(IRS, self.case, {"state": "zz", "terms": "example club, sample foundation", "fixture": str(IRS / "fixtures" / "eo_zz.csv")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        names = {r[0] for r in self.q("SELECT name FROM entities WHERE type='Business' AND name IN ('SAMPLE FOUNDATION','UNRELATED GARDEN SOCIETY','NOBODY IN PARTICULAR','EXAMPLE COMMUNITY CLUB INC')")}
        self.assertEqual(names, {"SAMPLE FOUNDATION"})            # UNRELATED GARDEN SOCIETY matched only on its care-of line: listed, not recorded
        v = lambda f: self.q("SELECT value FROM facts WHERE field=? AND entity_id=(SELECT id FROM entities WHERE name='SAMPLE FOUNDATION')", f)
        self.assertEqual((v("ein"), v("ntee_code"), v("irs_income_amount"), v("address")), ([("990000002",)], [("T20",)], [("12000",)], [("2 TEST RD, TESTTOWN, ZZ 00002",)]))
        self.assertEqual(v("irs_revenue_amount"), [])                                           # blank values are not recorded
        md = evhelp.read(out["folder"], "content.md")
        self.assertIn("2 match(es); 1 recorded", md)
        self.assertIn("| 990000003 | UNRELATED GARDEN SOCIETY | ELSEWHERE | C20 | 199001 | 5000 | 2000 | not recorded: the name only partly matches", md)
        self.assertIn("990000003", next(Path(out["folder"], "originals").glob("*.csv")).read_text())   # every match is still kept in the original

    def test_irs_a_broad_word_records_only_the_organization_named_in_the_places_given_or_an_ein_asked_for(self):
        biz = lambda: {r[0] for r in self.q("SELECT name FROM entities WHERE type='Business' AND name IN ('SAMPLE FOUNDATION','UNRELATED GARDEN SOCIETY','NOBODY IN PARTICULAR','EXAMPLE COMMUNITY CLUB INC')")}
        fx = str(IRS / "fixtures" / "eo_zz.csv")
        out = runner.run(IRS, self.case, {"state": "zz", "terms": "example, sample, nobody", "near": "Elsewhere, 0009", "fixture": fx})
        self.assertEqual(biz(), set())                                                           # "sample" is SAMPLE FOUNDATION's name, but it is in Testtown
        self.assertIn('same name as "sample" but in TESTTOWN, outside the places given', evhelp.read(out["folder"], "content.md"))
        runner.run(IRS, self.case, {"state": "zz", "terms": "sample, example", "near": "testtown", "eins": "99-0000003", "fixture": fx})
        self.assertEqual(biz(), {"SAMPLE FOUNDATION", "UNRELATED GARDEN SOCIETY"})               # a name match in the place given, and the EIN asked for
        runner.run(IRS, self.case, {"state": "zz", "terms": "example", "record_all": "true", "fixture": fx})
        self.assertIn("EXAMPLE COMMUNITY CLUB INC", biz())                                       # the old behaviour, only when asked

    def test_irs_name_rule(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bmf", IRS / "fetch.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        self.assertTrue(m.is_close("THE HARBOR NOTE CLUB INC", "Harbor Note Club"))
        self.assertTrue(m.is_close("ECHOES OF BRASS FOUNDATION", "echoes of brass"))
        self.assertTrue(m.is_close("RIVERTON ARTS GUILD", "Riverton Arts Guild"))
        for name in ("SAINT PETERS LUTHERAN CHURCH", "ST PETERS EXAMPLE CHURCH", "KJ BR 102 ST PETER THE APOSTLE SOC"):
            self.assertFalse(m.is_close(name, "st peter"), name)
        self.assertFalse(m.is_close("ANYTHING", "inc"))                                          # a term that is only generic words matches nothing

if __name__ == "__main__":
    unittest.main()

class EducatorBatch(unittest.TestCase):
    def test_batch_loads_every_found_profile_and_reports_the_missing(self):
        OH = ROOT / "connectors" / "oh" / "educator-core"
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        out = runner.run(OH, case, {"state_ids": "ZZ0000011, ZZ0000012 ZZ0000099 ZZ0000011", "fixture": str(OH / "fixtures")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        md = evhelp.read(out["folder"], "content.md")
        self.assertIn("2 of 3 found", md); self.assertIn("ZZ0000099", md)
        con = sqlite3.connect(case / "datastore" / "case.db")
        ids = {r[0] for r in con.execute("SELECT value FROM facts WHERE field='state_id'")}
        self.assertTrue({"ZZ0000011", "ZZ0000012"} <= ids)
        years = {r[0] for r in con.execute("SELECT value FROM facts WHERE field='birth_year' AND entity_id IN (SELECT entity_id FROM facts WHERE field='state_id' AND value='ZZ0000012')")}
        con.close()
        self.assertEqual(years, {"1975"})
        self.assertEqual(len(list(Path(out["folder"], "originals").glob("profile-*.json"))), 2)

class BoardDocsVotes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.V = ROOT / "connectors" / "us" / "boarddocs-votes"
        self.inputs = {"site": "https://go.boarddocs.com/zz/example/Board.nsf", "committee": "X", "from": "2026-03-01", "to": "2026-03-31", "board": "Example School Board",
                       "parent": "Example City Schools", "members": "Lee Sample Jr. = Lee Sample\nAlex Sampson = Alex Sampson", "fixture": str(self.V / "fixtures" / "feed.json")}
    def tearDown(self):
        shutil.rmtree(self.tmp)
    def q(self, sql, *p):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try: return con.execute(sql, p).fetchall()
        finally: con.close()

    def test_votes_roll_calls_and_board_are_recorded(self):
        out = runner.run(self.V, self.case, self.inputs)
        self.assertEqual((out["board_notes"], ingest.verify_manifest(out["folder"])), (3, []))
        rows = self.q("SELECT title, mover, seconder, result, yes_n, no_n, absent_n, ballots_json FROM board_notes WHERE kind='vote' ORDER BY meeting_date, record_ref")
        self.assertEqual(rows[0][:7], ("1. Approve the consent agenda", "Pat Example", "Sam Sample", "Motion Carried", 3, 1, 1))
        self.assertEqual(json.loads(rows[0][7]), {"Pat Example": "Yes", "Sam Sample": "Yes", "Alex Sampson": "Yes", "Robin Test": "No", "Lee Sample": "Absent"})   # the name fix merged the two spellings
        self.assertEqual(rows[2][3], "Motion Failed")
        self.assertEqual(self.q("SELECT COUNT(*) FROM entities WHERE name='Example School Board' AND type='Business'")[0][0], 1)

    def test_rerun_updates_votes_in_place(self):
        runner.run(self.V, self.case, self.inputs)
        runner.run(self.V, self.case, self.inputs)
        self.assertEqual(self.q("SELECT COUNT(*) FROM board_notes WHERE kind='vote'")[0][0], 3)
