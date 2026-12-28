import json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import aiqueue, narrative, store


class Narrative(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)
        self.p = store.add_entity(self.con, "Person", "Jane Roe", "Board member; my own note.", "EV-0001")
        self.org = store.add_entity(self.con, "Business", "Example Schools", "", "")
        store.add_fact(self.con, self.p, "role", "Board member", date="2024-01-01", evidence="EV-0001")
        store.add_fact(self.con, self.p, "birth_date", "1970-01-01"); store.add_fact(self.con, self.p, "birth_year", "1970")
        self.con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,source_evidence) VALUES (?,?,?,?,?,?,?)",
                         (store.new_id(), self.p, self.org, "board member of", "rumored", "heard secondhand", "EV-0001"))
        self.con.execute("INSERT INTO evidence(ev_id,slug,title,folder) VALUES ('EV-0001','x','Board minutes','x')")
        self.con.commit()

    def desc(self):
        return self.con.execute("SELECT description FROM entities WHERE id=?", (self.p,)).fetchone()[0]

    def test_send_queues_one_task_and_a_second_click_adds_nothing(self):
        r = narrative.send(self.con, self.p, actor="me")
        self.assertEqual((r["ref"], r["state"]), (narrative.ref(self.p), "added"))
        self.assertEqual(narrative.send(self.con, self.p)["state"], "already")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM actions WHERE ref LIKE 'NAR-%'").fetchone()[0], 1)
        with self.assertRaises(LookupError):
            narrative.send(self.con, "nope")

    def test_the_ai_pass_gets_the_record_and_its_ties_with_the_birth_year_but_not_the_full_date(self):
        narrative.send(self.con, self.p); self.con.commit()
        [t] = aiqueue.claim(self.con)
        ctx = t["narrative_context"]
        self.assertEqual(ctx["name"], "Jane Roe")
        self.assertEqual(ctx["connections"][0]["status"], "rumored")
        self.assertEqual(ctx["evidence_titles"][0]["title"], "Board minutes")
        self.assertNotIn("1970-01-01", json.dumps(ctx)); self.assertIn("birth_year", [f["field"] for f in ctx["facts"]])
        self.assertNotIn("subject_facts", t)

    def test_submit_puts_a_dated_ai_block_in_the_description_and_a_new_one_replaces_it(self):
        narrative.send(self.con, self.p); [t] = aiqueue.claim(self.con)
        self.assertTrue(aiqueue.submit(self.con, t["id"], "Jane Roe sits on the board (EV-0001).\n\nA tie to Example Schools is a rumor."))
        human, body, date = narrative.split(self.desc())
        self.assertEqual((human, date), ("Board member; my own note.", store.today()))
        self.assertTrue(body.startswith("Jane Roe sits on the board"))
        self.assertIn(f"[AI narrative {store.today()}]", self.desc())
        aiqueue.review(self.con, t["id"], True, "me")
        narrative.send(self.con, self.p); [t] = aiqueue.claim(self.con)
        aiqueue.submit(self.con, t["id"], "A second narrative.")
        self.assertEqual(self.desc().count("[AI narrative"), 1)
        self.assertEqual(narrative.split(self.desc())[1], "A second narrative.")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM entity_edits WHERE entity_id=? AND action='ai_narrative'", (self.p,)).fetchone()[0], 2)

    def test_rejecting_it_in_triage_takes_the_narrative_out_and_keeps_the_note(self):
        narrative.send(self.con, self.p); [t] = aiqueue.claim(self.con)
        aiqueue.submit(self.con, t["id"], "Narrative text.")
        aiqueue.review(self.con, t["id"], False, "me")
        self.assertEqual(self.desc(), "Board member; my own note.")

    def test_a_long_narrative_is_cut_at_a_sentence_and_the_description_stays_editable(self):
        narrative.apply(self.con, self.p, "Sentence one is here. " * 300)
        d = self.desc()
        self.assertLessEqual(len(d), narrative.MAX_DESC)
        self.assertTrue(d.endswith("."))
        self.assertEqual(narrative.apply(self.con, self.p, "  "), None)


if __name__ == "__main__":
    unittest.main()
