import shutil, sys, tempfile, types, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import caserules, store
from ui.api import share

class ShareOriginals(unittest.TestCase):
    """An older item whose file as received is original.<ext> (recorded as text) still sends that file; a reference-only item sends none."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "datastore").mkdir()
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)
        for ev in ("EV-0001", "EV-0002"):
            d = self.tmp / "evidence" / "items" / f"{ev}-profile"; d.mkdir(parents=True)
            (d / "original.json").write_text('{"name": "Pat Example"}')
            self.con.execute("INSERT INTO evidence(ev_id,slug,title,folder) VALUES (?,?,?,?)", (ev, "profile", "Educator profile", f"evidence/items/{ev}-profile"))
            self.con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256,text_md) VALUES (?,?,?,?,?,?,?,?)",
                             (store.new_id(), ev, f"evidence/items/{ev}-profile/original.json", "text", ".json", 23, "ab" * 32, '{"name": "Pat Example"}'))
        caserules.add(self.con, "reference_only", "evidence", "EV-0002", "public record")
        self.con.commit()
        self.ctx = types.SimpleNamespace(case_dir=self.tmp)

    def test_original_json_goes_and_reference_only_stays(self):
        sel = share.collect(self.ctx, {"ev_ids": ["EV-0001", "EV-0002"], "include_originals": True})
        by = {e["ev_id"]: e for e in sel["evidence"]}
        self.assertEqual([f["bundle_name"] for f in by["EV-0001"]["files"]], ["original.json"])
        self.assertEqual((by["EV-0002"]["files"], by["EV-0002"].get("reference")), ([], True))
        md = share.summary(sel)
        self.assertIn("Listed as a reference", md); self.assertIn("**EV-0002**", md)

if __name__ == "__main__":
    unittest.main()
