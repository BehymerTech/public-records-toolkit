import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import aiqueue, edit, enrich, store
import ai_sweep

TEXT = "Experience\nProgram Manager\nNorthwind Group · Full-time\nMar 2023 - May 2026\nAssociate Project Manager\nRiverton Software\nJan 2018 - Present\n"

class FactSpans(unittest.TestCase):
    """A job title the AI pass proposes carries its start and end when the evidence states them; a date the evidence does not show is left off."""
    def setUp(self):
        self.con = store.connect(":memory:")
        c = self.con
        c.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-0401','Profile','x','')")
        c.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f1','EV-0401','text/p1.txt','text',?)", (TEXT,))
        self.p = store.person(c, "Orla Quennell")[0]
        self.a = aiqueue.add_task(c, "Review the profile")

    def title(self, value, quote, **kw):
        return {"type": "fact", "entity": "Orla Quennell", "field": "title", "value": value, "confidence": "high", "evidence": "EV-0401", "quote": quote, **kw}

    def test_title_with_its_dates_is_recorded_as_a_span(self):
        out = enrich.process(self.con, self.a, [self.title("Program Manager", "Program Manager\nNorthwind Group · Full-time", start="Mar 2023", end="May 2026"),
                                                self.title("Associate Project Manager", "Associate Project Manager\nRiverton Software", start="Jan 2018", end="Present")])
        self.assertEqual(out["applied"], 2)
        rows = dict(((v, (d, e)) for v, d, e in self.con.execute("SELECT value, date, date_end FROM facts WHERE entity_id=? AND field='title'", (self.p,))))
        self.assertEqual(rows, {"Program Manager": ("2023-03", "2026-05"), "Associate Project Manager": ("2018-01", "present")})
        summaries = [r[0] for r in self.con.execute("SELECT summary FROM ai_enrichments ORDER BY rowid")]
        self.assertEqual(summaries[0], "Add to Orla Quennell: title = Program Manager (Mar 2023 – May 2026)")

    def test_a_date_not_in_the_evidence_is_left_off_and_said(self):
        enrich.process(self.con, self.a, [self.title("Program Manager", "Program Manager\nNorthwind Group · Full-time", start="2019", end="May 2026")])
        self.assertEqual(self.con.execute("SELECT date, date_end FROM facts WHERE field='title'").fetchone(), (None, "2026-05"))
        self.assertIn("start date 2019 left off: not in the evidence", self.con.execute("SELECT reason FROM ai_enrichments").fetchone()[0])

    def test_the_end_date_can_be_corrected_by_hand(self):
        enrich.process(self.con, self.a, [self.title("Program Manager", "Program Manager\nNorthwind Group · Full-time", start="Mar 2023")])
        fid = self.con.execute("SELECT id FROM facts WHERE field='title'").fetchone()[0]
        edit.edit_fact(self.con, fid, date_end="2026-05")
        self.assertEqual(self.con.execute("SELECT date, date_end FROM facts WHERE id=?", (fid,)).fetchone(), ("2023-03", "2026-05"))
        with self.assertRaises(ValueError):
            edit.edit_fact(self.con, fid, date_end="May 2026")

    def test_the_sweep_asks_for_the_dates(self):
        self.assertIn('"start"', ai_sweep.PROMPT); self.assertIn('"end": "present"', ai_sweep.PROMPT)

    def test_a_rerun_fills_in_missing_dates_on_the_same_documents_fact_only(self):
        enrich.process(self.con, self.a, [self.title("Program Manager", "Program Manager\nNorthwind Group · Full-time")])          # first pass: no dates
        store.add_fact(self.con, self.p, "title", "Program Manager", evidence="EV-0999", date="2020")                             # the same title from another document
        enrich.process(self.con, self.a, [self.title("Program Manager", "Program Manager\nNorthwind Group · Full-time", start="Mar 2023", end="May 2026")])
        rows = sorted(self.con.execute("SELECT source_evidence, date, date_end FROM facts WHERE field='title'").fetchall())
        self.assertEqual(rows, [("EV-0401", "2023-03", "2026-05"), ("EV-0999", "2020", None)])
        self.assertTrue(any("Dates added" in r[0] for r in self.con.execute("SELECT summary FROM action_events WHERE action_id=?", (self.a,))))
        fid = self.con.execute("SELECT id FROM facts WHERE source_evidence='EV-0401'").fetchone()[0]
        self.con.execute("UPDATE facts SET date='2023-04' WHERE id=?", (fid,))                                                     # a person's date is never changed
        enrich.process(self.con, self.a, [self.title("Program Manager", "Program Manager\nNorthwind Group · Full-time", start="Mar 2023", end="May 2026")])
        self.assertEqual(self.con.execute("SELECT date FROM facts WHERE id=?", (fid,)).fetchone()[0], "2023-04")

if __name__ == "__main__":
    unittest.main()


class KeepUnreviewed(unittest.TestCase):
    """Sending a task back to the AI pass before its write-up was reviewed keeps that write-up as an AI comment."""
    def test_unreviewed_write_up_survives_a_rerun(self):
        con = store.connect(":memory:")
        a = aiqueue.add_task(con, "Review the profile")
        con.execute("UPDATE actions SET ai_state='working' WHERE id=?", (a,))
        aiqueue.submit(con, a, "First write-up: three employers")
        aiqueue.hand_off(con, a, "ai", "joe")
        con.execute("UPDATE actions SET ai_state='working' WHERE id=?", (a,))
        aiqueue.submit(con, a, "Date pass only")
        bodies = [r[0] for r in con.execute("SELECT body FROM comments WHERE target_id=? AND kind='ai'", (a,))]
        self.assertEqual(len(bodies), 1); self.assertIn("First write-up: three employers", bodies[0])
        aiqueue.review(con, a, True, "joe")                            # a reviewed result is not copied twice when sent back
        aiqueue.hand_off(con, a, "ai", "joe")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM comments WHERE target_id=? AND kind='ai'", (a,)).fetchone()[0], 2)


class NotDuplicates(unittest.TestCase):
    """Two records recorded as different people are no longer offered as duplicates, and joining them is refused."""
    def test_separate_pair(self):
        from datastore import duplicates, merge
        con = store.connect(":memory:")
        a = store.person(con, "Orla Quennell")[0]; b = store.person(con, "Orlah Quennell")[0]
        self.assertTrue(any({a, b} == {x, y} for x, y, *_ in duplicates.candidates(con)))
        duplicates.separate(con, a, b, "both on different lines of one HR list", "joe")
        self.assertFalse(any({a, b} == {x, y} for x, y, *_ in duplicates.candidates(con)))
        self.assertIn("recorded as different", " ".join(merge.check(con, [a, b])["conflicts"]))
        with self.assertRaises(merge.MergeError):
            merge.merge(con, a, [b])


class PayLineDocuments(unittest.TestCase):
    """A pay line's document is its file address, not its file name: many meetings attach a file called HR.pdf."""
    def test_doc_is_the_file_address(self):
        from datastore import careers
        con = store.connect(":memory:")
        a = store.person(con, "Pat Example")[0]
        store.add_fact(con, a, "pay_event", "$100", note="ADMINISTRATION New Hire 11/26/18 001 Administration Clerk $100 Annually [BoardDocs attachment (HR.pdf)]",
                       date="2018-11-13", url="https://example.org/files/AAA/$file/")
        self.assertEqual([e["doc"] for e in careers.events(con, a)], ["https://example.org/files/AAA/$file/"])


class SubTasks(unittest.TestCase):
    """Completing a parent completes its open sub-tasks; reopening it puts them back; a parent lists the changes waiting on its sub-tasks."""
    def setUp(self):
        from datastore import triage
        self.t = triage
        self.con = store.connect(":memory:")
        mk = lambda ref, st="pending": (lambda i: (self.con.execute("INSERT INTO actions(id,ref,kind,title,status) VALUES (?,?,?,?,?)", (i, ref, "follow_up", ref, st)), i)[1])(store.new_id())
        self.p, self.a, self.b, self.done = mk("SUM-9"), mk("DOC-1"), mk("DOC-2", "with_agency"), mk("DOC-3", "complete")
        for c in (self.a, self.b, self.done):
            triage.set_parent(self.con, c, self.p)
        self.g = mk("DOC-4"); triage.set_parent(self.con, self.g, self.a)        # a sub-task of a sub-task

    def st(self, i):
        return self.con.execute("SELECT status FROM actions WHERE id=?", (i,)).fetchone()[0]

    def test_complete_cascades_and_reopen_restores(self):
        self.t.set_status(self.con, self.p, "complete", "joe")
        self.assertEqual([self.st(i) for i in (self.a, self.b, self.done, self.g)], ["complete"] * 4)
        self.t.set_status(self.con, self.p, "pending", "joe", "undo")
        self.assertEqual([self.st(i) for i in (self.a, self.b, self.done, self.g)], ["pending", "with_agency", "complete", "pending"])

    def test_parent_lists_waiting_sub_task_changes(self):
        import json
        from ui.api import actions as api_actions
        self.con.execute("INSERT INTO ai_enrichments(id,action_id,kind,summary,confidence,evidence,quote,status,reason,payload,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (store.new_id(), self.g, "fact", "Orla Quennell: title = Clerk", "medium", "", "", "proposed", "stated medium confidence", json.dumps({}), store.today()))
        got = api_actions._sub_changes(self.con, self.p)
        self.assertEqual([(c["from_ref"], c["status"]) for c in got], [("DOC-4", "proposed")])


class ClosedTasksNotWaitingForReview(unittest.TestCase):
    """A task closed with its AI write-up unread keeps the write-up, but no longer counts as waiting for review."""
    def test_counts_skip_closed_tasks(self):
        from datastore import aiqueue
        con = store.connect(":memory:")
        for ref, st in (("DOC-1", "pending"), ("DOC-2", "complete")):
            con.execute("INSERT INTO actions(id,ref,kind,title,status,review_state,ai_result) VALUES (?,?,?,?,?,?,?)", (store.new_id(), ref, "follow_up", ref, st, "needed", "write-up"))
        self.assertEqual(aiqueue.counts(con)["to_review"], 1)


class MentionSnippets(unittest.TestCase):
    """A mention's text starts and ends on whole words, at sentence edges when near, keeps the text's spacing, and shows "…" where it is cut."""
    def test_whole_words_and_sentences(self):
        from datastore.identity import snippet
        t = ("Orla Quennell would not comment further. “No comment. It is old news,” she said when reached by a Northwind Gazette reporter. "
             "State records say the permit was denied, which would have expired long before the Riverton vote was held this year.")
        a = t.index("Northwind Gazette")
        self.assertEqual(snippet(t, a, a + 17), "It is old news,” she said when reached by a Northwind Gazette reporter.")
        long = "word " * 80 + "Orla Quennell" + " more" * 80
        a = long.index("Orla")
        s = snippet(long, a, a + 13)
        self.assertTrue(s.startswith("…word ") and s.endswith("more…") and "Orla Quennell" in s and len(s) <= 262)
        t = "list: **Orla Quennell**: clerk"
        a = t.index("Orla")
        self.assertIn("**Orla Quennell**:", snippet(t, a, a + 13))

    def test_abbreviations_do_not_end_a_sentence(self):
        from datastore.identity import snippet
        t = "Riverton Board Member Orla Quennell on Tuesday, Dec. 16, met Dr. Pat Roe and Casey D. Lund. Then the meeting ended."
        a = t.index("Orla")
        self.assertEqual(snippet(t, a, a + 13), "Riverton Board Member Orla Quennell on Tuesday, Dec. 16, met Dr. Pat Roe and Casey D. Lund.")

    def test_a_page_break_starts_a_sentence(self):
        from datastore.identity import snippet
        t = "the end of a page without a stop\n--- page 2 ---\nThe board barred Orla Quennell after a 2013 vote in Riverton."
        a = t.index("Orla")
        self.assertEqual(snippet(t, a, a + 13), "The board barred Orla Quennell after a 2013 vote in Riverton.")

    def test_a_sentence_start_just_out_of_reach_is_still_used(self):
        from datastore.identity import snippet
        t = "Earlier text ends here.\n--- page 2 ---\n     The state board barred the applicant from getting an educator or pupil activity license after a 2013 vote in the Northwind County court for theft."
        a = t.index("Northwind")
        self.assertTrue(snippet(t, a, a + 16).startswith("The state board"))
