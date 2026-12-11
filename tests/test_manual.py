import shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
from datastore import ingest, layout
from runner import config, connector, pipeline, run as runner, schedule

CONN = ROOT / "connectors"

class Manual(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"; self.addCleanup(shutil.rmtree, self.tmp)
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.specs = config.discover(CONN)

    def test_every_manual_connector_has_a_source_link_steps_and_a_reason(self):
        manual = [s for s in self.specs.values() if s.get("kind") == "manual"]
        self.assertTrue(manual)
        for s in manual:
            m = s["manual"]
            self.assertTrue(m["url"].startswith("https://") and m["why_manual"] and len(m["steps"]) >= 3, s["id"])
            names = {i["name"] for i in s["inputs"]}
            used = {k for step in m["steps"] + [m.get("save_as", "")] for k in __import__("re").findall(r"\{(\w+)\}", step)}
            self.assertLessEqual(used - {"date"}, names, f"{s['id']} uses an input it does not declare")
            if m.get("url_input"):
                self.assertIn(m["url_input"], names)

    def test_a_manual_connector_cannot_be_run_or_scheduled_but_can_be_saved(self):
        spec = self.specs["oh-sos-business-search"]
        with self.assertRaises(runner.ConnectorError) as c:
            runner.run(spec["_dir"], self.case, {"business": "x"})
        self.assertIn("captured by hand", str(c.exception))
        with self.assertRaises(config.ConfigError):
            config.save(self.case, self.specs, "sos-x", "oh-sos-business-search", {"business": "Example LLC"}, "weekly")
        self.assertEqual(config.save(self.case, self.specs, "sos-x", "oh-sos-business-search", {"business": "Example LLC"})["schedule"], "manual")

    def test_a_manual_manifest_without_steps_is_refused(self):
        d = self.tmp / "bad"; d.mkdir()
        (d / "connector.yaml").write_text("id: x-bad\nkind: manual\njurisdiction: US\ntitle: t\ntier: T1\nsensitivity: normal\nmanual: {url: 'https://example.org/', why_manual: 'because'}\n")
        with self.assertRaises(ValueError):
            connector.load(d)

    def test_an_upload_records_where_it_was_captured_from_in_the_evidence(self):
        pipeline.accept(self.case, "oh-sos-Example LLC-2026-12-10.txt", b"Example LLC filing history. Entity 123456. Active.",
                        {"connector": "oh-sos-business-search", "title": "Ohio SOS", "url": "https://businesssearch.ohiosos.gov/", "ref": "business: Example LLC"})
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual([r["status"] for r in res], ["done"])
        folder = next(layout.evidence_items_dir(self.case).glob(f"{res[0]['ev_id']}-*"))
        md = evhelp.read(folder, "content.md")
        self.assertIn("captured by hand per connector oh-sos-business-search", md)
        self.assertIn("business: Example LLC", md)
        self.assertEqual(evhelp.row(folder)["source_location"], "https://businesssearch.ohiosos.gov/")
        self.assertEqual([e["action"] for e in evhelp.events(folder)], ["collected"])
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["originals"])                     # nothing on disk but the original
        self.assertEqual(list((self.case / "dropbox" / "inbox").glob("*")), [])                       # the sidecar is consumed with the file

if __name__ == "__main__":
    unittest.main()
