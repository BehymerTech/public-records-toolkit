import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import evhelp
from datastore import aiqueue, enrich, ingest, store
from runner import run as runner

class Mentions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"; ingest.build(self.case, self.db)
        con = store.connect(self.db)
        self.a = store.person(con, "Jocelyn Rhynard")[0]; [con.execute("INSERT INTO entities(id,type,name,raw_name,name_key) VALUES (?,?,?,?,?)", (i, "Person", "Pat Twin", "Pat Twin", "pat twin")) for i in ("twin1", "twin2")]
        self.b = store.named(con, "Business", "Sophisticated-C, LLC"); con.commit(); con.close()
        self.drop = self.case / "dropbox" / "inbox"; self.drop.mkdir(parents=True, exist_ok=True)
        self.f = self.drop / "disclosure.txt"
        self.f.write_text("Ethics filing. Filer: Rhynard, Jocelyn\nBusiness: Sophisticated-C LLC, 818 Meredith St.\nPat Twin was also named.\n")
        self.work = self.tmp / "work"; (self.work / "text").mkdir(parents=True); (self.work / "text" / "p1.txt").write_text(self.f.read_text())

    def test_entity_index_leaves_out_shared_names(self):
        con = store.connect(self.db); names = {e["n"] for e in runner.entity_index(con)}; con.close()
        self.assertIn("Jocelyn Rhynard", names); self.assertIn("Sophisticated-C, LLC", names); self.assertNotIn("Pat Twin", names)

    def test_file_evidence_notes_where_a_document_names_someone_in_the_case(self):
        spec = Path(ROOT / "connectors" / "tools" / "file-evidence")
        out = runner.run(spec, self.case, {"file": str(self.f), "work_dir": str(self.work)})
        con = sqlite3.connect(self.db)
        rows = con.execute("SELECT e.name, f.field, f.source_evidence, f.loaded_from FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field='mention'").fetchall()
        con.close()
        names = sorted(r[0] for r in rows)
        self.assertEqual(names, ["Jocelyn Rhynard", "Sophisticated-C, LLC"])                       # shared name Pat Twin is left alone
        self.assertTrue(all(r[2] == out["ev_id"] and r[3] == "connector:tool-file-evidence" for r in rows))
        self.assertIn("2 name(s)", evhelp.read(out["folder"], "content.md"))

    def test_ai_sees_what_ingest_recorded_and_approval_uses_the_normal_fact_path(self):
        spec = Path(ROOT / "connectors" / "tools" / "file-evidence")
        out = runner.run(spec, self.case, {"file": str(self.f), "work_dir": str(self.work)})
        con = store.connect(self.db)
        a = aiqueue.add_task(con, f"Review {out['ev_id']} for findings", ref=f"DOC-{out['ev_id']}")
        con.execute("UPDATE actions SET source_evidence=? WHERE id=?", (out["ev_id"], a))
        ctx = aiqueue.claim(con, 5)
        mine = next(c for c in ctx if c["id"] == a)
        self.assertEqual({r["entity"] for r in mine["recorded_from_this_document"]}, {"Jocelyn Rhynard", "Sophisticated-C, LLC"})
        # a proposed change, approved in bulk, becomes an ordinary fact with the document, its tier and a record reference
        con.execute("UPDATE evidence SET tier='T1', source_location='https://example.org/f.pdf' WHERE ev_id=?", (out["ev_id"],))
        enrich.process(con, a, [{"type": "fact", "entity": "Sophisticated-C, LLC", "field": "address_on_filing", "value": "818 Meredith St.", "confidence": "medium", "evidence": out["ev_id"], "quote": "Business: Sophisticated-C LLC, 818 Meredith St."}])
        ids = enrich.verified_proposed(con, [a]); self.assertEqual(len(ids), 1)
        self.assertEqual(enrich.bulk(con, ids, "apply", "joe"), {"done": 1, "skipped": []})
        row = con.execute("SELECT source_evidence, tier, source_url, record_ref, loaded_from FROM facts WHERE field='address_on_filing'").fetchone()
        self.assertEqual(row, (out["ev_id"], "T1", "https://example.org/f.pdf", f"{out['ev_id']}:ai", "ai-pass"))
        self.assertEqual(enrich.bulk(con, ids, "apply", "joe")["done"], 0)                           # already recorded: not applied twice
        con.close()

if __name__ == "__main__":
    unittest.main()
