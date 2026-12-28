"""The AI pass's view of the whole case: the read-only case query tool, the case rules in every task, the rule checks on proposals, and the AI review date."""
import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import aiqueue, casequery, enrich, store

def ev(con, ev_id, title, text):
    con.execute("INSERT INTO evidence(ev_id,title,collected,folder) VALUES (?,?,?,?)", (ev_id, title, "2026-01-02", f"items/{ev_id}"))
    con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES (?,?,?,?,?)", (store.new_id(), ev_id, f"items/{ev_id}/originals/a.pdf", "original", text))

class CaseQuery(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.case = self.tmp / "case"; self.case.mkdir()
        con = store.connect(self.case / "datastore" / "case.db")
        self.orla = store.add_entity(con, "Person", "Orla Quennell")
        self.nw = store.add_entity(con, "Business", "Northwind Tutoring LLC")
        self.gaz = store.add_entity(con, "Business", "Northwind Gazette")
        store.add_fact(con, self.orla, "role", "Treasurer", evidence="EV-9001")
        store.add_fact(con, self.orla, "birth_date", "1970-01-01", evidence="EV-9001"); store.add_fact(con, self.orla, "birth_year", "1970")
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,source_evidence) VALUES (?,?,?,?,?,?)", ("l1", self.orla, self.nw, "Owner", "confirmed", "EV-9001"))
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,source_evidence) VALUES (?,?,?,?,?,?)", ("l2", self.nw, self.gaz, "Advertiser", "unverified", "EV-9002"))
        ev(con, "EV-9001", "Riverton filing", "Orla Quennell, treasurer of Northwind Tutoring LLC, signed for the Riverton contract. Caller: Pell Vantry.")
        ev(con, "EV-9002", "Gazette ad", "Northwind Tutoring LLC paid the Northwind Gazette for an advertisement.")
        con.execute("INSERT INTO case_rules(id,kind,target_type,target_id,label,note,active,created) VALUES (?,?,?,?,?,?,1,?)", ("r1", "withhold_term", "term", "Pell Vantry", "victim", "do not name", "2026-01-01"))
        con.execute("INSERT INTO case_rules(id,kind,target_type,target_id,label,note,active,created) VALUES (?,?,?,?,?,?,1,?)", ("r2", "internal_only", "evidence", "EV-9002", "ad copy", "internal", "2026-01-01"))
        store.rebuild_search(con); con.commit()
        self.con = con; self.addCleanup(con.close)

    def cli(self, *args):
        p = subprocess.run([sys.executable, str(ROOT / "tools" / "case_query.py"), str(self.case), *args], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_search_finds_text_records_and_facts_and_hides_withheld_words(self):
        out = self.cli("search", "Riverton")
        self.assertEqual([e["ev_id"] for e in out["evidence"]], ["EV-9001"])
        self.assertNotIn("Pell Vantry", json.dumps(self.cli("evidence", "EV-9001")))
        self.assertIn("[withheld]", self.cli("evidence", "EV-9001")["text"])
        self.assertEqual([r["name"] for r in self.cli("search", "Northwind")["records"]][:1], ["Northwind Gazette"])

    def test_entity_holds_the_whole_record_with_the_birth_year_but_not_the_full_date(self):
        out = self.cli("entity", "orla quennell")
        self.assertEqual(out["name"], "Orla Quennell")
        self.assertEqual([c["other"] for c in out["connections"]], ["Northwind Tutoring LLC"])
        self.assertNotIn("1970-01-01", json.dumps(out)); self.assertIn(("birth_year", "1970"), [(f["field"], f["value"]) for f in out["facts"]])
        self.assertEqual(out["evidence_citing"][0]["ev_id"], "EV-9001")
        self.assertIn("matches", self.cli("entity", "Northwind"))                      # several records: the candidates, not a guess

    def test_path_follows_recorded_connections(self):
        out = self.cli("path", "Orla Quennell", "Northwind Gazette")
        self.assertEqual([s["to"] for s in out["chains"][0]], ["Northwind Tutoring LLC", "Northwind Gazette"])
        self.assertEqual(self.cli("path", "Orla Quennell", "Northwind Gazette", "--depth", "1")["chains"], [])

    def test_evidence_pages_long_text(self):
        out = self.cli("evidence", "EV-9002", "--limit", "20")
        self.assertTrue(out["more"]); self.assertEqual(out["next_offset"], 20)
        self.assertEqual(out["case_rules"][0]["kind"], "internal_only")

    def test_the_tool_cannot_write(self):
        con = casequery.connect(self.case)
        with self.assertRaises(Exception):
            con.execute("DELETE FROM entities")

    def test_every_task_carries_the_case_rules_and_the_subject_record(self):
        aid = aiqueue.add_task(self.con, "Check Orla", subject_entity_id=self.orla)
        row = self.con.execute("SELECT id, ref, kind, title, status, status_text, next_step, source_evidence, subject_entity_id FROM actions WHERE id=?", (aid,)).fetchone()
        c = aiqueue.context(self.con, row)
        self.assertTrue(any(r.startswith("internal_only on evidence EV-9002") for r in c["case_rules"]))
        self.assertEqual(c["subject_record"]["connections"][0]["other"], "Northwind Tutoring LLC")
        self.assertNotIn("Pell Vantry", json.dumps(c))

    def test_the_ai_reads_text_stored_on_originals(self):
        self.assertIn("Riverton contract", json.dumps(aiqueue.evidence_text(self.con, ["EV-9001"])))

    def test_proposals_about_the_dead_or_with_withheld_words_are_refused(self):
        store.add_fact(self.con, self.orla, "date_of_death", "2025-01-01", evidence="EV-9001")
        aid = aiqueue.add_task(self.con, "Review EV-9001", source_evidence="EV-9001", ref="DOC-EV-9001")
        out = enrich.process(self.con, aid, [{"type": "fact", "entity": "Orla Quennell", "field": "role", "value": "signed for the Riverton contract",
                                               "evidence": "EV-9001", "quote": "Orla Quennell, treasurer of Northwind Tutoring LLC, signed for the Riverton contract", "confidence": "high"},
                                              {"type": "finding", "category": "note", "issue": "Pell Vantry was the caller on the contract",
                                               "evidence": "EV-9001", "quote": "signed for the Riverton contract", "confidence": "low"}])
        self.assertEqual((out["applied"], out["proposed"]), (0, 0))
        self.assertEqual(len(out["blocked"]), 2)

    def test_a_finished_review_dates_the_item_and_unreviewed_items_can_be_queued(self):
        self.assertEqual(aiqueue.queue_reviews(self.con)["added"], 2)                 # both items never reviewed
        aiqueue.claim(self.con, refs=["DOC-EV-9001"])
        tid = self.con.execute("SELECT id FROM actions WHERE ref='DOC-EV-9001'").fetchone()[0]
        self.assertTrue(aiqueue.submit(self.con, tid, "Reviewed."))
        self.assertEqual(self.con.execute("SELECT ai_reviewed FROM evidence WHERE ev_id='EV-9001'").fetchone()[0], store.today())
        self.assertEqual(aiqueue.queue_reviews(self.con), {"queued": 0, "added": 0, "already": 1, "missing": []})
        self.assertEqual(aiqueue.queue_reviews(self.con, ["EV-0000"])["missing"], ["EV-0000"])

    def test_the_default_ai_command_may_run_only_the_query_tool(self):
        import ai_sweep
        cmd = ai_sweep.default_command()
        self.assertIn("case_query.py", cmd); self.assertNotIn("Edit", cmd); self.assertNotIn("Write", cmd)

if __name__ == "__main__":
    unittest.main()
