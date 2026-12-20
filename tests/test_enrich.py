import json, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import aiqueue, enrich, store
import ai_sweep

TEXT = "Marisol Quillfeather, Board Member, Riverton City SD. Business: Marisol Quillfeather LLC (owner). Spouse: Matthew Quillfeather."

class Enrich(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:")
        c = self.con
        c.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-0324','Disclosure','x','')")
        c.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f1','EV-0324','text/p1.txt','text',?)", (TEXT,))
        self.j = store.person(c, "Marisol Quillfeather")[0]; self.m = store.person(c, "Matthew Quillfeather")[0]
        self.llc = store.named(c, "Business", "Marisol Quillfeather LLC")
        self.a = aiqueue.add_task(c, "Review the disclosure")
        c.execute("UPDATE actions SET ai_state='working' WHERE id=?", (self.a,))

    def fact(self, **kw):
        return {"type": "fact", "entity": "Marisol Quillfeather", "field": "business_interest", "value": "Marisol Quillfeather LLC", "confidence": "high", "evidence": "EV-0324", "quote": "Business: Marisol Quillfeather LLC (owner)", **kw}

    def status(self):
        return [(r[0], r[1]) for r in self.con.execute("SELECT kind,status FROM ai_enrichments ORDER BY rowid")]

    def test_a_dated_event_or_own_words_can_be_proposed_but_a_home_address_cannot(self):
        out = enrich.process(self.con, self.a, [self.fact(field="event", value="Business: Marisol Quillfeather LLC", confidence="medium", start="2024-03"),
                                                self.fact(field="statement", value="Business: Marisol Quillfeather LLC (owner).", quote="Business: Marisol Quillfeather LLC (owner).", confidence="medium"),
                                                self.fact(field="home_address", value="Marisol Quillfeather LLC", confidence="medium")])
        reasons = [r[0] for r in self.con.execute("SELECT reason FROM ai_enrichments ORDER BY rowid")]
        self.assertTrue(reasons[0].startswith("stated medium confidence")); self.assertEqual(reasons[1], "stated medium confidence")
        self.assertEqual(reasons[2], "home_address is not a field the AI pass may add")

    def test_an_event_says_what_happened_and_always_waits_for_a_person(self):
        enrich.process(self.con, self.a, [self.fact(field="event", value="Quillfeather LLC", confidence="high"),
                                          self.fact(field="event", value="Business: Marisol Quillfeather LLC", confidence="high")])
        rows = list(self.con.execute("SELECT status, reason FROM ai_enrichments ORDER BY rowid"))
        self.assertTrue(rows[0][1].startswith("an event's value must say what happened"))
        self.assertEqual(rows[1], ("proposed", "events and contracts are always approved by a person"))

    def test_a_statement_is_the_whole_sentence_not_a_phrase_from_it(self):
        enrich.process(self.con, self.a, [self.fact(field="statement", value="Marisol Quillfeather LLC", quote="Business: Marisol Quillfeather LLC", confidence="medium")])
        enrich.process(self.con, self.a, [self.fact(field="statement", value="Business: Marisol Quillfeather", quote="Business: Marisol Quillfeather", confidence="medium")])
        reasons = [r[0] for r in self.con.execute("SELECT reason FROM ai_enrichments ORDER BY rowid")]
        self.assertEqual(reasons[0], "a statement's value must be the whole quote")
        self.assertTrue(reasons[1].startswith("a statement must be whole sentences"), reasons[1])

    def test_verified_high_confidence_fact_is_recorded_and_can_be_undone(self):
        out = enrich.process(self.con, self.a, [self.fact()])
        self.assertEqual(out["applied"], 1)
        row = self.con.execute("SELECT value, source_evidence, loaded_from, match_basis, note FROM facts WHERE entity_id=? AND field='business_interest'", (self.j,)).fetchone()
        self.assertEqual(row[:4], ("Marisol Quillfeather LLC", "EV-0324", "ai-pass", "ai-verified-quote")); self.assertIn("Business: Marisol Quillfeather LLC", row[4])
        self.assertIn(("Applied automatically: Add to Marisol Quillfeather: business_interest = Marisol Quillfeather LLC", "ai"), self.con.execute("SELECT summary, actor FROM action_events WHERE action_id=?", (self.a,)).fetchall())
        self.assertEqual(enrich.process(self.con, self.a, [self.fact()])["skipped"], 1)                                   # already recorded: not added twice
        eid = self.con.execute("SELECT id FROM ai_enrichments").fetchone()[0]
        self.assertTrue(enrich.undo(self.con, eid, "joe")); self.assertIsNone(self.con.execute("SELECT 1 FROM facts WHERE field='business_interest'").fetchone())
        self.assertEqual(self.status(), [("fact", "undone")])

    def test_a_finding_is_proposed_never_recorded_automatically_and_goes_to_the_register_when_approved(self):
        f = {"type": "finding", "entity": "Marisol Quillfeather", "category": "Conflict of Interest!", "issue": "Board member also owns a business named in the disclosure", "detail": "Check board votes.",
             "confidence": "high", "evidence": "EV-0324", "quote": "Business: Marisol Quillfeather LLC (owner)"}
        out = enrich.process(self.con, self.a, [f, dict(f, entity="", issue="Spouse is named on the disclosure and should be checked", quote="Spouse: Matthew Quillfeather.")])
        self.assertEqual((out["applied"], out["proposed"]), (0, 2))                                          # even at high confidence: a person decides
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM findings WHERE loaded_from='ai-pass'").fetchone()[0], 0)
        self.assertEqual(enrich.process(self.con, self.a, [f])["skipped"], 1)                                # the same finding is not proposed twice
        ids = enrich.verified_proposed(self.con); self.assertEqual(len(ids), 2)                              # so "approve all" includes them
        self.assertEqual(enrich.bulk(self.con, ids, "apply", "joe")["done"], 2)
        rows = self.con.execute("SELECT entity_id, category, status, issue, source_evidence, loaded_from FROM findings WHERE loaded_from='ai-pass' ORDER BY issue").fetchall()
        self.assertEqual(rows[0][1:], ("conflict-of-interest", "open", "Board member also owns a business named in the disclosure", "EV-0324", "ai-pass")); self.assertEqual(rows[0][0], self.j)
        self.assertIsNone(rows[1][0])
        eid = self.con.execute("SELECT id FROM ai_enrichments WHERE kind='finding' ORDER BY rowid").fetchone()[0]
        self.assertTrue(enrich.undo(self.con, eid, "joe")); self.assertEqual(self.con.execute("SELECT COUNT(*) FROM findings WHERE loaded_from='ai-pass'").fetchone()[0], 1)
        self.assertEqual(enrich.process(self.con, self.a, [dict(f, issue="short")])["proposed"], 1)           # an unusable one is kept for a person, with the reason
        self.assertIn("no issue stated", self.con.execute("SELECT reason FROM ai_enrichments ORDER BY rowid DESC LIMIT 1").fetchone()[0])

    def test_deciding_one_change_leaves_its_siblings_untouched(self):
        enrich.process(self.con, self.a, [self.fact(confidence="medium"), self.fact(confidence="medium", field="role", value="Treasurer", quote="Treasurer: Marisol Quillfeather")])
        ids = [r[0] for r in self.con.execute("SELECT id FROM ai_enrichments ORDER BY rowid")]
        self.assertEqual(len(ids), 2)
        enrich.dismiss(self.con, ids[0], "joe")
        self.assertEqual([r[0] for r in self.con.execute("SELECT status FROM ai_enrichments ORDER BY rowid")], ["dismissed", "proposed"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE loaded_from='ai-pass'").fetchone()[0], 0)

    def test_approving_a_change_that_is_already_recorded_adds_nothing(self):
        t2 = aiqueue.add_task(self.con, "Review the disclosure again")
        self.con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-0325','Other','y','')")
        self.con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f2','EV-0325','text/p1.txt','text',?)", (TEXT,))
        t3, t4 = aiqueue.add_task(self.con, "Third look"), aiqueue.add_task(self.con, "Fourth")
        for t in (self.a, t2, t3): enrich.process(self.con, t, [self.fact(confidence="medium")])                                              # three tasks propose the same fact
        enrich.process(self.con, t4, [self.fact(confidence="medium", evidence="EV-0325")])                                                     # a fourth from another evidence item
        ids = [r[0] for r in self.con.execute("SELECT id FROM ai_enrichments ORDER BY rowid")]
        self.assertEqual(len(ids), 2)                                                                                                         # three tasks, one document: one proposal, noted as also found; the other document is kept
        self.assertIn("also found in", self.con.execute("SELECT reason FROM ai_enrichments WHERE id=?", (ids[0],)).fetchone()[0])
        self.assertEqual(enrich.apply(self.con, ids[0], "joe"), (True, ""))
        self.assertEqual(enrich.apply(self.con, ids[1], "joe"), (True, ""))                                                                  # a second document is corroboration: kept
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE field='business_interest' AND loaded_from='ai-pass'").fetchone()[0], 2)
        self.assertEqual([r[0] for r in self.con.execute("SELECT status FROM ai_enrichments ORDER BY rowid")], ["applied", "applied"])

    def test_a_change_naming_a_record_that_does_not_exist_can_create_it_when_a_person_approves(self):
        q = "Business: Marisol Quillfeather LLC (owner)"
        enrich.process(self.con, self.a, [{"type": "link", "from": "Marisol Quillfeather", "to": "Brand New Club", "kind": "Website designer for", "confidence": "medium", "evidence": "EV-0324", "quote": q},
                                          {"type": "fact", "entity": "Brand New Club", "field": "email", "value": "x@example.org", "confidence": "medium", "evidence": "EV-0324", "quote": q + " x@example.org"}])
        lk = self.con.execute("SELECT id, payload FROM ai_enrichments WHERE kind='link'").fetchone()
        miss = enrich.for_actions(self.con, [self.a])[self.a]
        self.assertEqual([m["name"] for c in miss for m in c["missing"]], ["Brand New Club", "Brand New Club"])
        ok, why = enrich.apply(self.con, lk[0], "joe")
        self.assertFalse(ok); self.assertIn("not a record yet", why)                                  # says what to do, not "not complete"
        self.assertEqual(enrich.apply(self.con, lk[0], "joe", create={"b": "Business"}), (True, ""))
        n = self.con.execute("SELECT COUNT(*) FROM entities WHERE name='Brand New Club' AND type='Business'").fetchone()[0]
        self.assertEqual(n, 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM links WHERE kind='Website designer for'").fetchone()[0], 1)

    def test_a_name_that_probably_means_an_existing_record_offers_it_and_can_use_it(self):
        biz = store.named(self.con, "Business", "Brand New Club Inc.")
        q = "Business: Marisol Quillfeather LLC (owner)"
        enrich.process(self.con, self.a, [{"type": "link", "from": "Marisol Quillfeather", "to": "Brand New Club", "kind": "Member of", "confidence": "medium", "evidence": "EV-0324", "quote": q}])
        c = enrich.for_actions(self.con, [self.a])[self.a][0]
        m = c["missing"][0]
        self.assertEqual((m["name"], m["matches"][0]["id"], m["guess"]), ("Brand New Club", biz, "use:" + biz))
        self.assertEqual(enrich.apply(self.con, c["id"], "joe", use={"b": biz}), (True, ""))
        self.assertEqual(self.con.execute("SELECT b_entity_id FROM links WHERE kind='Member of'").fetchone()[0], biz)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM entities WHERE name LIKE 'Brand New Club%'").fetchone()[0], 1)      # nothing new was created

    def test_what_is_not_verified_is_only_proposed_and_never_applied(self):
        cases = [self.fact(quote="Business: Some Other Company (owner)"),              # quote not in the evidence
                 self.fact(evidence="EV-9999"),                                        # no such evidence
                 self.fact(confidence="medium"),                                       # not stated high
                 self.fact(field="alias"),                                             # not an allowed field
                 self.fact(value="Marisol Quillfeather Holdings"),                          # value not in the quote
                 self.fact(entity="Nobody Atall"),                                     # no such record
                 self.fact(quote="short")]                                             # no real quote
        out = enrich.process(self.con, self.a, cases)
        self.assertEqual((out["applied"], out["proposed"]), (0, 7))
        self.assertIsNone(self.con.execute("SELECT 1 FROM facts WHERE loaded_from='ai-pass'").fetchone())
        reasons = [r[0] for r in self.con.execute("SELECT reason FROM ai_enrichments ORDER BY rowid")]
        self.assertIn("word for word", reasons[0]); self.assertIn("does not exist", reasons[1]); self.assertIn("medium confidence", reasons[2])
        self.assertIn("not a field", reasons[3]); self.assertIn("not in the quote", reasons[4])

    def test_the_same_proposal_twice_is_kept_once(self):
        medium = self.fact(confidence="medium")
        enrich.process(self.con, self.a, [medium]); out = enrich.process(self.con, self.a, [medium])
        self.assertEqual((out["skipped"], self.con.execute("SELECT COUNT(*) FROM ai_enrichments").fetchone()[0]), (1, 1))

    def test_ambiguous_name_is_never_applied(self):
        self.con.execute("INSERT INTO entities(id,type,name,raw_name,name_key) SELECT 'dup','Person',name,name,name_key FROM entities WHERE id=?", (self.j,))
        out = enrich.process(self.con, self.a, [self.fact()])
        self.assertEqual(out["applied"], 0)

    def test_link_needs_both_ends_named_in_the_quote_and_is_unverified(self):
        link = {"type": "link", "from": "Matthew Quillfeather", "to": "Marisol Quillfeather", "kind": "Spouse of", "confidence": "high", "evidence": "EV-0324", "quote": "Spouse: Matthew Quillfeather."}
        self.assertEqual(enrich.process(self.con, self.a, [link])["applied"], 1)             # one end by name, the other by the shared surname in the quote
        self.assertEqual(self.con.execute("SELECT status, source_evidence FROM links").fetchone(), ("unverified", "EV-0324"))        # never confirmed by the AI
        eid = self.con.execute("SELECT id FROM ai_enrichments").fetchone()[0]
        self.assertTrue(enrich.undo(self.con, eid, "joe")); self.assertEqual(self.con.execute("SELECT COUNT(*) FROM links").fetchone()[0], 0)
        elsewhere = dict(link, to="Marisol Quillfeather LLC", kind="Owner of", quote="Spouse: Matthew Quillfeather.")
        self.assertEqual(enrich.process(self.con, self.a, [elsewhere])["applied"], 0)       # the quote does not name the LLC

    def test_off_setting_keeps_everything_for_review_and_people_can_apply(self):
        out = enrich.process(self.con, self.a, [self.fact()], {"auto_apply": "off", "fields": enrich.ALLOWED_FIELDS})
        self.assertEqual((out["applied"], out["proposed"]), (0, 1))
        eid = self.con.execute("SELECT id FROM ai_enrichments").fetchone()[0]
        self.assertEqual(enrich.apply(self.con, eid, "joe"), (True, "")); self.assertEqual(enrich.apply(self.con, eid, "joe")[0], False)
        self.assertEqual(self.con.execute("SELECT decided_by FROM ai_enrichments").fetchone()[0], "joe")

    def test_rejecting_the_write_up_undoes_the_automatic_changes(self):
        aiqueue.submit(self.con, self.a, "Found the LLC.", proposals=[self.fact()])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE loaded_from='ai-pass'").fetchone()[0], 1)
        aiqueue.review(self.con, self.a, False, "joe")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE loaded_from='ai-pass'").fetchone()[0], 0)
        self.assertEqual(self.status(), [("fact", "undone")])

    def test_sweep_parses_proposals(self):
        reply = 'x {"results": [{"id": "a", "result_md": "ok", "proposals": [{"type": "fact"}, 5]}, {"id": "b", "result_md": "ok2"}]} y'
        self.assertEqual(ai_sweep.parse_proposals(reply, {"a", "b"}), {"a": [{"type": "fact"}]})
        self.assertIn("ONLY when something still has to be done", ai_sweep.PROMPT)

    def test_an_older_database_accepts_findings_after_the_upgrade(self):
        import sqlite3, tempfile
        d = tempfile.mkdtemp(); p = Path(d) / "case.db"
        con = store.connect(p)
        old = con.execute("SELECT sql FROM sqlite_master WHERE name='ai_enrichments'").fetchone()[0].replace("'fact','link','finding'", "'fact','link'")
        con.execute("DROP TABLE ai_enrichments"); con.execute(old); con.commit(); con.close()
        con = store.connect(p)                                                      # connecting upgrades it
        self.assertIn("'finding'", con.execute("SELECT sql FROM sqlite_master WHERE name='ai_enrichments'").fetchone()[0])
        a = aiqueue.add_task(con, "x")
        con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,status,created) VALUES ('e',?,'finding','{}','proposed','2026-01-01')", (a,))

if __name__ == "__main__":
    unittest.main()
