import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
from datastore import ingest, store
from runner import run as runner

AG = ROOT / "connectors" / "us" / "arcgis-features"
JOB = ROOT / "connectors" / "tools" / "address-parcels"
LAYER = "https://gis.example.gov/arcgis/rest/services/Parcels/MapServer/0"

class AddressParcels(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        for n in ("1 Example Street, Springfield", "PO Box 9 Springfield 00001", "Somewhere vague"):
            store.named(con, "Address", n)
        con.commit(); con.close()

    def test_arcgis_several_addresses_make_one_item_with_a_section_each(self):
        out = runner.run(AG, self.case, {"layer_url": LAYER, "addresses": "1 Example St, Springfield 00001\n2 Example St", "fixture": str(AG / "fixtures" / "layer.json")})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        md = evhelp.read(out["folder"], "content.md")
        self.assertEqual(md.count("\n## "), 2)
        self.assertEqual(sorted(p.name for p in Path(out["folder"], "originals").glob("features-*.json")), ["features-1.json", "features-2.json"])

    def test_job_looks_up_only_street_addresses_once_per_retry_window(self):
        r = runner.run_job(JOB, self.case, {"layer_url": LAYER, "fixture": str(AG / "fixtures" / "layer.json")})
        self.assertEqual(r["looked_up"], 1)                                # the PO box and the vague line are not looked up
        state = json.loads((self.case / "config" / "state" / "address-parcels.json").read_text())
        self.assertEqual(list(state), ["1 EXAMPLE ST"])
        self.assertTrue(Path(r["evidence"]).is_dir())
        again = runner.run_job(JOB, self.case, {"layer_url": LAYER, "fixture": str(AG / "fixtures" / "layer.json")})
        self.assertEqual(again["looked_up"], 0)

if __name__ == "__main__":
    unittest.main()
