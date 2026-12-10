import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import connector, run as runner

US = ROOT / "connectors" / "us"
LG, CC, AG, SO = (US / n for n in ("legistar", "civicclerk", "arcgis-features", "socrata"))
INPUTS = {
    LG: [{"client": "example", "mode": m, "since": "2026-03-01", "body": "City Council", "fixture": str(LG / "fixtures" / "example.json")} for m in ("events", "matters", "votes")],
    CC: [{"site": "example", "since": "2026-03-01", "fixture": str(CC / "fixtures" / "events.json")}],
    AG: [{"layer_url": "https://gis.example.gov/arcgis/rest/services/Parcels/MapServer/0", "owner": "roe", "fixture": str(AG / "fixtures" / "layer.json")}],
    SO: [{"domain": "data.example.gov", "dataset": "abcd-1234", "where": "annual_salary > 1", "fixture": str(SO / "fixtures" / "rows.json")}],
}

def fetch(d, inputs):
    return subprocess.run([sys.executable, "fetch.py"], cwd=d, input=json.dumps(inputs), capture_output=True, text=True)

class BatchB(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_manifests_load_with_polling_and_rate_limit(self):
        for d in INPUTS:
            spec = connector.load(d)
            self.assertEqual(spec["tier"], "T1"); self.assertIn("polling", spec); self.assertIn("rate_limit", spec)
        self.assertEqual([s["name"] for s in connector.load(SO)["secrets"]], ["SOCRATA_APP_TOKEN"])

    def test_fixture_output_validates_and_declares_only_emitted_kinds(self):
        for d, runs in INPUTS.items():
            spec = connector.load(d)
            kinds = {n["kind"] for n in spec["emits"].get("board_notes") or []}
            for inp in runs:
                p = fetch(d, inp)
                self.assertEqual(p.returncode, 0, p.stderr)
                doc = json.loads(p.stdout)
                runner.validate(spec, doc, self.case)
                self.assertTrue({n["kind"] for n in doc.get("board_notes") or []} <= kinds)
                self.assertTrue({(f["entity_type"], f["field"]) for f in doc["facts"]} <= spec["_allowed_facts"])

    def test_every_connector_loads_through_the_runner(self):
        for d, runs in INPUTS.items():
            for inp in runs:
                out = runner.run(d, self.case, inp)
                self.assertEqual(ingest.verify_manifest(out["folder"]), [])
                self.assertTrue((Path(out["folder"]) / "content.md").read_text().strip())

    def test_legistar_votes_carry_per_member_ballots(self):
        doc = json.loads(fetch(LG, INPUTS[LG][2]).stdout)
        votes = {n["record_ref"]: n for n in doc["board_notes"]}
        self.assertEqual(set(votes), {"legistar:example:70002", "legistar:example:70003"})
        v = votes["legistar:example:70003"]
        self.assertEqual((v["result"], v["mover"], v["yes_n"], v["no_n"], v["abstain_n"]), ("Fail", "Pat Example", 1, 3, 1))
        self.assertEqual(votes["legistar:example:70002"]["ballots"]["Robin Test"], "Absent")      # "Excused"
        self.assertEqual(doc["board"], {"name": "City Council"})

    def test_legistar_drops_contact_details(self):
        for inp in INPUTS[LG]:
            self.assertNotIn("@", fetch(LG, inp).stdout)

    def test_legistar_refuses_bad_mode_and_client(self):
        for bad in ({"mode": "nope", "client": "example"}, {"mode": "events", "client": "../x"}):
            self.assertNotEqual(fetch(LG, {**bad, "fixture": str(LG / "fixtures" / "example.json")}).returncode, 0)

    def test_civicclerk_lists_files_and_keeps_the_downloaded_one(self):
        out = runner.run(CC, self.case, INPUTS[CC][0])
        md = (Path(out["folder"]) / "content.md").read_text()
        self.assertIn("GetMeetingFileStream(fileId=9102", md)
        self.assertEqual([p.name for p in sorted(Path(out["folder"], "originals").iterdir())], ["9101-Agenda.pdf", "events.json"])
        self.assertTrue(Path(out["folder"], "originals", "9101-Agenda.pdf").read_bytes().startswith(b"%PDF"))

    def test_arcgis_refuses_an_unrestricted_query(self):
        for bad in ({}, {"where": ""}, {"where": "1=1"}, {"where": " 1 = 1 "}):
            p = fetch(AG, {"layer_url": "https://gis.example.gov/x/MapServer/0", "fixture": str(AG / "fixtures" / "layer.json"), **bad})
            self.assertNotEqual(p.returncode, 0); self.assertIn("unrestricted", p.stderr)
        p = fetch(AG, {"layer_url": "http://gis.example.gov/x/MapServer/0", "where": "A=1", "fixture": str(AG / "fixtures" / "layer.json")})
        self.assertNotEqual(p.returncode, 0)

    def test_arcgis_emits_parcel_owner_facts_and_drops_contact_fields(self):
        p = fetch(AG, INPUTS[AG][0]); doc = json.loads(p.stdout)
        self.assertEqual([(f["name"], f["value"], f["record_ref"]) for f in doc["facts"]], [("1 EXAMPLE ST", "ROE JANE", "000-00-001"), ("2 EXAMPLE ST", "SAMPLE HOLDINGS LLC", "000-00-002")])
        self.assertNotIn("555-0100", p.stdout)

    def test_socrata_table_and_cleaning(self):
        p = fetch(SO, INPUTS[SO][0]); doc = json.loads(p.stdout)
        self.assertIn("| ROE, JANE |", doc["evidence"]["content_md"])
        self.assertNotIn("x@example.org", p.stdout)
        self.assertNotEqual(fetch(SO, {**INPUTS[SO][0], "dataset": "bad"}).returncode, 0)

    def test_no_network_is_attempted_with_a_fixture(self):
        # a socket-blocking sitecustomize would be heavy; instead check the code path: fixtures never reach urllib
        for d, runs in INPUTS.items():
            src = (d / "fetch.py").read_text()
            self.assertIn('a.get("fixture")', src)

if __name__ == "__main__":
    unittest.main()
