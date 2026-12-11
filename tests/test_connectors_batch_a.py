import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
from datastore import ingest
from runner import connector, run as runner

US = ROOT / "connectors" / "us"
PP, USA, SEC, FEC = (US / n for n in ("propublica-nonprofits", "usaspending", "sec-edgar", "fec"))

# (connector dir, inputs using a fixture, fixture name)
CASES = [
    (PP, {"mode": "search", "query": "example charter", "state": "zz"}, "search.json"),
    (PP, {"mode": "organization", "ein": "99-0000001"}, "organization.json"),
    (USA, {"recipient": "Example Contractors LLC"}, "awards.json"),
    (SEC, {"company": "Example Contractors"}, "company.json"),
    (FEC, {"mode": "contributions", "query": "Roe, Jane"}, "contributions.json"),
    (FEC, {"mode": "candidates", "query": "Roe"}, "candidates.json"),
    (FEC, {"mode": "committees", "query": "Example"}, "committees.json"),
]

def fetch(d, inputs, fx):
    """Run fetch.py directly with the network made unusable, so any call fails loudly."""
    guard = Path(tempfile.mkdtemp()); sitecustomize = guard / "sitecustomize.py"
    sitecustomize.write_text("import socket\ndef _no(*a, **k): raise RuntimeError('network call attempted')\nsocket.socket.connect = _no\nsocket.getaddrinfo = _no\n")
    try:
        env = {**os.environ, "PYTHONPATH": str(guard)}
        env.pop("FEC_API_KEY", None)
        p = subprocess.run([sys.executable, "fetch.py"], cwd=d, input=json.dumps({**inputs, "fixture": str(d / "fixtures" / fx)}), capture_output=True, text=True, env=env, timeout=60)
    finally:
        shutil.rmtree(guard)
    return p

class BatchA(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_manifests_load_and_validate(self):
        for d in (PP, USA, SEC, FEC):
            spec = connector.load(d)
            self.assertEqual(spec["tier"], "T1"); self.assertIn("rate_limit", spec); self.assertIn("polling", spec)
            self.assertIn("fixture", {i["name"] for i in spec["inputs"]})
        self.assertEqual([s["name"] for s in connector.load(FEC)["secrets"]], ["FEC_API_KEY"])

    def test_fixture_runs_make_no_network_call_and_validate(self):
        for d, inputs, fx in CASES:
            with self.subTest(connector=d.name, fixture=fx):
                p = fetch(d, inputs, fx)
                self.assertEqual(p.returncode, 0, p.stderr)
                doc = json.loads(p.stdout)
                runner.validate(connector.load(d), doc, self.case)           # raises on any contract violation

    def test_facts_only_use_declared_pairs(self):
        for d, inputs, fx in CASES:
            allowed = connector.load(d)["_allowed_facts"]
            for f in json.loads(fetch(d, inputs, fx).stdout)["facts"]:
                self.assertIn((f["entity_type"], f["field"]), allowed)

    def test_runner_loads_each_connector_through_the_case(self):
        for d, inputs, fx in CASES:
            with self.subTest(connector=d.name, fixture=fx):
                out = runner.run(d, self.case, {**inputs, "fixture": str(d / "fixtures" / fx)})
                self.assertEqual(ingest.verify_manifest(out["folder"]), [])
                self.assertTrue(evhelp.read(out["folder"], "content.md") is not None)

    def test_propublica_organization_facts(self):
        doc = json.loads(fetch(PP, CASES[1][1], "organization.json").stdout)
        rev = {f["date"]: f["value"] for f in doc["facts"] if f["field"] == "revenue"}
        self.assertEqual(rev, {"2024-06-30": "591097", "2023-06-30": "480000"})
        self.assertEqual({f["value"] for f in doc["facts"] if f["field"] == "ein"}, {"99-0000001"})
        self.assertIn("download-filing", doc["evidence"]["content_md"])
        self.assertEqual(json.loads(fetch(PP, CASES[0][1], "search.json").stdout)["facts"], [])     # search hits are name matches only

    def test_usaspending_award_facts(self):
        doc = json.loads(fetch(USA, CASES[2][1], "awards.json").stdout)
        awards = {f["record_ref"]: f for f in doc["facts"]}
        self.assertEqual(len(awards), 3)
        a = awards["usaspending:CONT_AWD_EX00000001_0000_-NONE-_-NONE-"]
        self.assertEqual((a["value"], a["date"]), ("125000.50", "2024-01-15"))
        self.assertIn("Department of Example", a["note"])
        only = json.loads(fetch(USA, {"recipient": "Example Contractors LLC", "award_type": "grants"}, "awards.json").stdout)
        self.assertEqual(len(only["facts"]), 1)

    def test_sec_filings_and_ambiguous_name(self):
        doc = json.loads(fetch(SEC, CASES[3][1], "company.json").stdout)
        refs = {f["record_ref"] for f in doc["facts"] if f["field"] == "sec_filing"}
        self.assertEqual(refs, {"sec:0009990001-25-000003", "sec:0009990001-25-000002", "sec:0009990001-24-000001"})
        self.assertIn("/Archives/edgar/data/9990001/000999000125000003/exco-10k.htm", doc["evidence"]["content_md"])
        amb = json.loads(fetch(SEC, {"company": "example"}, "company.json").stdout)
        self.assertEqual(amb["facts"], []); self.assertIn("Example Holdings Corp", amb["evidence"]["content_md"])
        only = json.loads(fetch(SEC, {"cik": "9990001", "forms": "10-K"}, "company.json").stdout)
        self.assertEqual(len([f for f in only["facts"] if f["field"] == "sec_filing"]), 1)

    def test_sec_declares_an_honest_user_agent_without_personal_details(self):
        src = (SEC / "fetch.py").read_text()
        self.assertIn("public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)", src)
        self.assertNotIn("@", src.split("UA =")[1].split("\n")[0])

    def test_fec_contributions_keep_city_state_only(self):
        p = fetch(FEC, CASES[4][1], "contributions.json")
        doc = json.loads(p.stdout)
        self.assertEqual({(f["entity_type"], f["name"]) for f in doc["facts"]}, {("Person", "ROE, JANE"), ("Business", "EXAMPLE CONTRACTORS LLC")})
        for f in doc["facts"]:
            self.assertEqual(f["field"], "political_contribution"); self.assertTrue(f["record_ref"].startswith("fec:"))
        blob = json.dumps(doc)
        for private in ("FAKE RD", "FAKE ST", "000010000", "000020000"):
            self.assertNotIn(private, blob)
        self.assertNotIn("TEACHER", json.dumps(doc["facts"]))
        self.assertIn("TESTVILLE, ZZ", doc["facts"][0]["note"])

    def test_fec_without_key_and_without_fixture_fails_clearly(self):
        env = {k: v for k, v in os.environ.items() if k != "FEC_API_KEY"}
        p = subprocess.run([sys.executable, "fetch.py"], cwd=FEC, input=json.dumps({"mode": "candidates", "query": "x"}), capture_output=True, text=True, env=env, timeout=30)
        self.assertNotEqual(p.returncode, 0); self.assertIn("FEC_API_KEY", p.stderr)

    def test_bad_inputs_are_refused(self):
        for d, bad in ((PP, {"mode": "nope"}), (PP, {"mode": "organization", "ein": "12"}), (USA, {"recipient": ""}), (USA, {"recipient": "x", "award_type": "x"}),
                       (SEC, {}), (FEC, {"mode": "x", "query": "y"})):
            p = subprocess.run([sys.executable, "fetch.py"], cwd=d, input=json.dumps(bad), capture_output=True, text=True, timeout=30)
            self.assertNotEqual(p.returncode, 0, bad)

if __name__ == "__main__":
    unittest.main()
