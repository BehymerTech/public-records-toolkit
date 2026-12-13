import os, shutil, stat, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runner import config, run as runner, schedule, secrets

CONN = ROOT / "connectors"

class Secrets(unittest.TestCase):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.case)
        self.specs = config.discover(CONN)
        os.environ.pop("COURTLISTENER_API_TOKEN", None)

    def test_store_is_private_validated_and_never_listed_with_values(self):
        self.assertFalse(next(r for r in secrets.status(self.case, self.specs) if r["name"] == "COURTLISTENER_API_TOKEN")["set"])
        secrets.put(self.case, self.specs, "COURTLISTENER_API_TOKEN", "abc123")
        f = self.case / "secrets" / "secrets.yaml"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600); self.assertEqual(stat.S_IMODE(f.parent.stat().st_mode), 0o700)
        row = next(r for r in secrets.status(self.case, self.specs) if r["name"] == "COURTLISTENER_API_TOKEN")
        self.assertEqual((row["set"], row["source"], "abc123" in repr(row)), (True, "stored", False))
        for bad in ("", "has space", "x" * 501):
            with self.assertRaises(ValueError): secrets.put(self.case, self.specs, "COURTLISTENER_API_TOKEN", bad)
        with self.assertRaises(ValueError): secrets.put(self.case, self.specs, "NOT_DECLARED", "v")
        secrets.clear(self.case, self.specs, "COURTLISTENER_API_TOKEN")
        self.assertFalse(next(r for r in secrets.status(self.case, self.specs) if r["name"] == "COURTLISTENER_API_TOKEN")["set"])

    def test_only_the_declaring_connector_gets_it_and_a_missing_one_is_a_clear_error_and_blocks_the_schedule(self):
        spec = self.specs["us-courtlistener"]
        with self.assertRaises(runner.ConnectorError) as c:
            runner.run(spec["_dir"], self.case, {"query": "x"})
        self.assertIn("API tokens", str(c.exception))
        cfg = {"name": "c", "connector": "us-courtlistener", "schedule": "weekly", "inputs": {"query": "x"}}
        self.assertIn("waiting for the CourtListener API token", schedule.status_of(cfg, spec, [], case_dir=self.case)["blocked"])
        secrets.put(self.case, self.specs, "COURTLISTENER_API_TOKEN", "tok")
        self.assertIsNone(schedule.status_of(cfg, spec, [], case_dir=self.case)["blocked"])
        self.assertEqual(secrets.env_for(self.case, spec)["COURTLISTENER_API_TOKEN"], "tok")
        self.assertNotEqual(secrets.env_for(self.case, self.specs["us-rdap"]).get("COURTLISTENER_API_TOKEN"), "tok")   # other connectors never get it

if __name__ == "__main__":
    unittest.main()
