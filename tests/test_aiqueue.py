import io, json, os, shutil, sqlite3, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
from datastore import actions, aiqueue, store
import ai_sweep

def add(con, ref, kind, title, nxt="", status="pending"):
    con.execute("INSERT INTO actions(id,ref,kind,title,status,next_step,loaded_from) VALUES (?,?,?,?,?,?,?)", (f"id-{ref}", ref, kind, title, status, nxt, "t"))

class Classify(unittest.TestCase):
    def test_wording_decides_and_outward_steps_need_a_person(self):
        c = aiqueue.classify
        self.assertEqual(c("follow_up", "Cross-check the two Smith records against the state list")[0], "ai")
        self.assertEqual(c("draft", "Letter to the board")[0], "ai")
        self.assertEqual(c("outreach", "Verify and email the clerk")[0], "human")
        self.assertEqual(c("follow_up", "Verify the license", "send the letter by certified mail")[0], "human")
        self.assertEqual(c("records_request", "Spirit Shop card statements")[0], "human")
        self.assertEqual(c("follow_up", "Ask the commission whether late fees were waived")[0], "human")
        self.assertEqual(c("follow_up", "Watch for replies to the outreach")[0], "human")
        self.assertEqual(c("follow_up", "Call the clerk and file the complaint")[0], "human")

class Queue(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.con = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(self.con.close)
        add(self.con, "1", "follow_up", "Verify identity of the two Smiths"); add(self.con, "2", "outreach", "Email the clerk")
        add(self.con, "3", "follow_up", "Check the timeline", status="complete"); self.con.commit()

    def row(self, ref):
        return self.con.execute("SELECT ai_class, ai_state, review_state, status FROM actions WHERE ref=?", (ref,)).fetchone()

    def test_a_tax_exempt_lookup_gets_no_document_review_its_biz_task_holds_it(self):
        today = store.today()
        for ev, title, conn in (("EV-0001", "Tax-exempt status lookup: Example Club", "workflow-business-exemption"), ("EV-0002", "Board minutes", "tool-file-evidence")):
            self.con.execute("INSERT INTO evidence(ev_id,slug,title,type,collected,folder) VALUES (?,?,?,?,?,?)", (ev, ev.lower(), title, "document", today, ev))
            self.con.execute("INSERT INTO evidence_events(id,ev_id,at,action,detail) VALUES (?,?,?,?,?)", (store.new_id(), ev, today, "collected", json.dumps({"connector": conn})))
        aiqueue.generate(self.con)
        self.assertEqual([r for r, in self.con.execute("SELECT ref FROM actions WHERE ref LIKE 'DOC-%'")], ["DOC-EV-0002"])

    def test_classify_queues_open_ai_tasks_only_and_is_idempotent(self):
        r = aiqueue.classify_all(self.con)
        self.assertEqual((r["ai"], r["human"], r["queued"]), (2, 1, 1))
        self.assertEqual(self.row("1")[:2], ("ai", "queued")); self.assertEqual(self.row("2")[:2], ("human", "")); self.assertEqual(self.row("3")[:2], ("ai", ""))
        self.assertEqual(aiqueue.classify_all(self.con)["queued"], 0)

    def test_the_ai_is_shown_the_investigators_comments_and_a_reply_requeues_the_task(self):
        aiqueue.classify_all(self.con)
        self.con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created) VALUES ('c1','action','id-1','Check the 2019 roster too, not just 2021.','J','2026-12-11')")
        t = aiqueue.claim(self.con)[0]
        self.assertEqual([(c["author"], c["text"]) for c in t["investigator_comments"]], [("J", "Check the 2019 roster too, not just 2021.")])
        self.assertNotIn("previous_ai_result", t)                                  # nothing written yet
        aiqueue.submit(self.con, t["id"], "First write-up."); self.con.commit()
        self.assertEqual(self.row("1")[1:3], ("done", "needed"))
        self.con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created) VALUES ('c2','action','id-1','Still missing 2019.','J','2026-12-12')")
        self.assertTrue(aiqueue.comment_added(self.con, "id-1"))
        self.assertEqual(self.row("1")[1:3], ("queued", ""))
        t2 = aiqueue.claim(self.con)[0]
        self.assertEqual((len(t2["investigator_comments"]), t2["previous_ai_result"]), (2, "First write-up."))
        self.assertFalse(aiqueue.comment_added(self.con, "id-1"))                  # being worked: left alone
        self.assertFalse(aiqueue.comment_added(self.con, "id-2"))                  # a person's task: left alone

    def test_claim_submit_review_cycle_never_touches_status(self):
        aiqueue.classify_all(self.con)
        t = aiqueue.claim(self.con); self.assertEqual([x["ref"] for x in t], ["1"]); self.assertEqual(self.row("1")[1], "working")
        self.assertEqual(aiqueue.claim(self.con), [])                                  # not handed out twice
        self.assertTrue(aiqueue.submit(self.con, "id-1", "Looks like two people (EV-0001)."))
        self.assertEqual(self.row("1"), ("ai", "done", "needed", "pending"))
        self.assertFalse(aiqueue.submit(self.con, "id-1", "again"))                    # only a working task takes a result
        self.assertEqual(aiqueue.counts(self.con)["to_review"], 1)
        self.assertEqual(aiqueue.review(self.con, "id-1", True), "accepted"); self.assertEqual(self.row("1")[2], "accepted")
        self.assertEqual(aiqueue.classify_all(self.con)["queued"], 0)                   # an accepted task is not queued again

    def test_claim_can_take_named_tasks(self):
        aiqueue.classify_all(self.con)
        t = aiqueue.claim(self.con, refs=["2"])
        self.assertEqual([x["ref"] for x in t], ["2"]); self.assertEqual(self.row("2")[1], "working")
        with self.assertRaises(LookupError): aiqueue.claim(self.con, refs=["no-such-task"])

    def test_rejecting_sends_it_to_a_person_for_good_and_manual_choices_stick(self):
        aiqueue.classify_all(self.con); aiqueue.claim(self.con); aiqueue.submit(self.con, "id-1", "x")
        aiqueue.review(self.con, "id-1", False)
        self.assertEqual(self.row("1")[:3], ("human", "", "rejected")); aiqueue.classify_all(self.con); self.assertEqual(self.row("1")[0], "human")
        self.assertEqual(aiqueue.set_class(self.con, "id-2", "ai"), 1); self.assertEqual(self.row("2")[:2], ("ai", "queued"))
        aiqueue.classify_all(self.con); self.assertEqual(self.row("2")[0], "ai")       # the rule would say human; the person's choice wins
        with self.assertRaises(ValueError): aiqueue.set_class(self.con, "id-2", "maybe")

    def test_stale_working_tasks_return_to_the_queue(self):
        aiqueue.classify_all(self.con); aiqueue.claim(self.con)
        self.con.execute("UPDATE actions SET ai_at='2020-01-01T00:00:00' WHERE ref='1'")
        self.assertEqual(len(aiqueue.claim(self.con)), 1)

    def test_add_task_and_context_carry_the_subject_facts(self):
        e = store.add_entity(self.con, "Person", "Casey Roe"); store.add_fact(self.con, e, "role", "Teacher", evidence="EV-0005")
        tid = aiqueue.add_task(self.con, "Check the pay history of Casey Roe", subject_entity_id=e)
        self.assertEqual(aiqueue.add_task(self.con, "x", ref="AI-1"), None)            # same ref is not added twice
        got = next(x for x in aiqueue.claim(self.con) if x["id"] == tid)
        self.assertEqual((got["subject"]["name"], got["subject_facts"][0]["value"]), ("Casey Roe", "Teacher"))

class Generate(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)
        import datetime
        self.today = datetime.date.today().isoformat(); self.old = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
        for ev, when in (("EV-0001", self.today), ("EV-0002", self.old)):
            self.con.execute("INSERT INTO evidence(ev_id,title,collected,content_md,folder) VALUES (?,?,?,?,?)", (ev, "Doc " + ev, when, "summary", "x"))
        self.con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256,text_md) VALUES ('f1','EV-0001','t.txt','text','txt',1,'', 'The board approved the lease.')")

    def test_new_documents_get_one_review_task_each_and_old_ones_are_left_alone(self):
        self.assertEqual(aiqueue.generate(self.con)["documents"], 1)
        self.assertEqual(aiqueue.generate(self.con)["documents"], 0)                       # not added twice
        aiqueue.classify_all(self.con)
        t = aiqueue.claim(self.con)
        self.assertEqual([x["ref"] for x in t], ["DOC-EV-0001"])
        self.assertEqual(t[0]["evidence"][0]["text"], "The board approved the lease.")     # the AI is shown the document itself
        self.assertIn("proposed findings", t[0]["next_step"])
        self.assertEqual(aiqueue.generate(self.con, doc_days=60)["documents"], 1)          # a wider window picks up the older one

    def test_a_claim_whose_support_moved_gets_a_recheck_task(self):
        c = self.con
        c.execute("INSERT INTO claims(id,ref,claim,status,source_evidence,updated) VALUES ('c1','C-1','The lease was approved','supported','EV-0001; EV-0099','2026-01-01')")
        c.execute("INSERT INTO claims(id,ref,claim,status,source_evidence,updated) VALUES ('c2','C-2','Fine claim','supported','EV-0001','2026-12-01')")
        c.execute("INSERT INTO claims(id,ref,claim,status,source_evidence,updated) VALUES ('c3','C-3','Retracted','retracted','EV-0099','2026-01-01')")
        c.execute("INSERT INTO findings(id,category,status,issue,record_ref,updated,loaded_from) VALUES ('f1','note','open','x','r1','2026-06-01','t')")
        c.execute("INSERT INTO claim_findings(claim_id,finding_id) VALUES ('c1','f1')")
        self.assertEqual(aiqueue.generate(c, doc_days=0)["claims"], 1)
        t = c.execute("SELECT title, next_step FROM actions WHERE ref='CLM-C-1'").fetchone()
        self.assertIn("EV-0099 is not in the case", t[1]); self.assertIn("changed after the claim", t[1])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM actions WHERE ref IN ('CLM-C-2','CLM-C-3')").fetchone()[0], 0)

class ConfirmIdentity(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)

    def person(self, name, **f):
        e = store.add_entity(self.con, "Person", name)
        for k, v in f.items(): store.add_fact(self.con, e, k, v)
        return e

    def test_only_a_close_but_not_exact_name_asks_for_a_check(self):
        self.person("Casey Roe"); new = self.person("Casey A. Roe")
        tid = aiqueue.confirm_identity(self.con, new, "EV-0009")
        t = self.con.execute("SELECT title, ai_class, ai_state, source_evidence FROM actions WHERE id=?", (tid,)).fetchone()
        self.assertIn("Casey A. Roe", t[0]); self.assertIn("Casey Roe", t[0]); self.assertEqual(t[1:], ("ai", "queued", "EV-0009"))
        self.assertIsNone(aiqueue.confirm_identity(self.con, new, "EV-0009"))              # asked once

    def test_a_name_with_no_close_neighbour_or_a_neighbour_the_records_rule_out_is_just_new(self):
        self.person("Casey Roe", state_id="ZZ1111111"); self.person("Dana Fox")
        self.assertIsNone(aiqueue.confirm_identity(self.con, self.person("Evan Lake"), "EV-1"))
        self.assertIsNone(aiqueue.confirm_identity(self.con, self.person("Casey A. Roe", state_id="ZZ2222222"), "EV-1"))     # a different official ID
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM actions").fetchone()[0], 0)

class Sweep(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.case = self.tmp / "case"; (self.case / "runs").mkdir(parents=True)
        con = store.connect(self.case / "datastore" / "case.db"); add(con, "1", "follow_up", "Verify the first"); add(con, "2", "follow_up", "Check the second"); con.commit(); con.close()
        self.fake = self.tmp / "ai.py"

    def ai(self, body):
        self.fake.write_text(body); return f"{sys.executable} {self.fake}"

    def state(self):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try: return {r[0]: r[1:] for r in con.execute("SELECT ref, ai_state, review_state, status, ai_result FROM actions")}
        finally: con.close()

    def test_run_stores_results_for_review_and_marks_the_rest_failed_for_a_person(self):
        cmd = self.ai('import sys,json\nt=json.loads(sys.stdin.read().split("TASKS:")[1])\nprint("```json");print(json.dumps({"results":[{"id":t[0]["id"],"result_md":"Checked; fine."},{"id":"not-asked","result_md":"ignored"}]}));print("```")')
        s = ai_sweep.run(self.case, 5, cmd)
        self.assertEqual((s["claimed"], s["submitted"], s["failed"]), (2, 1, 1))
        st = self.state()
        done = [v for v in st.values() if v[0] == "done"]; bad = [v for v in st.values() if v[0] == "failed"]
        self.assertEqual((len(done), done[0][1], done[0][3]), (1, "needed", "Checked; fine.")); self.assertEqual(len(bad), 1); self.assertIn("no usable result", bad[0][3])
        self.assertTrue(all(v[2] == "pending" for v in st.values()))                  # status untouched

    def test_a_crashing_or_garbled_ai_command_fails_the_tasks_without_losing_them(self):
        s = ai_sweep.run(self.case, 5, self.ai("import sys; sys.exit(3)"))
        self.assertEqual((s["submitted"], s["failed"]), (0, 2))
        s = ai_sweep.run(self.case, 5, self.ai("print('not json')")); self.assertEqual(s["claimed"], 0)   # failed tasks are not retried by themselves

    def test_cli_claim_and_submit_and_empty_run(self):
        out = io.StringIO()
        with redirect_stdout(out): ai_sweep.main(["classify", str(self.case)])
        self.assertEqual(json.loads(out.getvalue())["queued"], 2)
        out = io.StringIO()
        with redirect_stdout(out): ai_sweep.main(["claim", str(self.case), "--limit", "1"])
        self.assertEqual(len(json.loads(out.getvalue())), 1)
        self.assertEqual(ai_sweep.parse_results('x {"results":[{"id":"a","result_md":" "}]} y', {"a"}), {})
        self.assertEqual(ai_sweep.parse_results("no json", {"a"}), {})

class WithAgency(unittest.TestCase):
    def test_with_agency_parks_the_task_with_the_agency(self):
        from datastore import aiqueue as q, triage, lifecycle
        con = store.connect(":memory:")
        a = q.add_task(con, "Charity complaint")
        self.assertTrue(triage.set_status(con, a, "with_agency", "joe", "Ohio Attorney General"))
        self.assertEqual(con.execute("SELECT status, ai_state FROM actions WHERE id=?", (a,)).fetchone(), ("with_agency", ""))   # out of the AI queue
        self.assertEqual(q.claim(con, 5), []); self.assertFalse(q.hand_off(con, a, "ai"))
        self.assertEqual(q.owner({"status": "with_agency"})[0], "agency")
        self.assertEqual(lifecycle.assess({"status": "with_agency", "kind": "records_request", "due_date": "2020-01-01", "sent_date": "2020-01-01"}, None, None), ("with agency", []))
        self.assertEqual(triage.urgency({"status": "with_agency", "due_date": "2020-01-01"}, "2026-12-11"), ("low", "with an agency"))
        self.assertIn(("With an agency: Ohio Attorney General", "joe"), con.execute("SELECT summary, actor FROM action_events WHERE action_id=?", (a,)).fetchall())

    def test_older_database_is_upgraded(self):
        import sqlite3, tempfile, os
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "case.db")
            con = store.connect(db)
            sql = con.execute("SELECT sql FROM sqlite_master WHERE name='actions'").fetchone()[0]
            con.close()
            raw = sqlite3.connect(db); raw.execute("PRAGMA foreign_keys=OFF")
            raw.execute("ALTER TABLE actions RENAME TO actions_old")
            raw.execute(sql.replace(",'with_agency'", ""))                                   # the table as databases made before this status had it
            raw.execute("INSERT INTO actions(id,ref,kind,title,status) VALUES ('x','1','outreach','t','on_hold')")
            raw.execute("DROP TABLE actions_old"); raw.commit(); raw.close()
            con = store.connect(db)
            con.execute("UPDATE actions SET status='with_agency' WHERE id='x'")
            self.assertEqual(con.execute("SELECT status FROM actions WHERE id='x'").fetchone()[0], "with_agency")
            con.close()

class OnHold(unittest.TestCase):
    def test_on_hold_pauses_the_task(self):
        from datastore import aiqueue as q, triage, lifecycle
        con = store.connect(":memory:")
        a = q.add_task(con, "Check the deed against the roll")
        self.assertEqual(con.execute("SELECT ai_state FROM actions WHERE id=?", (a,)).fetchone()[0], "queued")
        self.assertTrue(triage.set_status(con, a, "on_hold", "joe", "waiting on the county"))
        self.assertEqual(con.execute("SELECT status, ai_state FROM actions WHERE id=?", (a,)).fetchone(), ("on_hold", ""))        # out of the AI queue
        self.assertEqual(q.claim(con, 5), []); self.assertFalse(q.hand_off(con, a, "ai"))
        q.classify_all(con); self.assertEqual(con.execute("SELECT ai_state FROM actions WHERE id=?", (a,)).fetchone()[0], "")      # and stays out
        self.assertEqual(q.owner({"status": "on_hold"})[0], "hold")
        self.assertEqual(lifecycle.assess({"status": "on_hold", "kind": "records_request", "due_date": "2020-01-01", "sent_date": "2020-01-01"}, None, None), ("on hold", []))
        self.assertEqual(triage.urgency({"status": "on_hold", "due_date": "2020-01-01"}, "2026-12-11")[0], "low")
        ev = con.execute("SELECT summary, actor FROM action_events WHERE action_id=?", (a,)).fetchall()
        self.assertIn(("Put on hold: waiting on the county", "joe"), ev)
        self.assertTrue(triage.set_status(con, a, "pending", "joe")); self.assertTrue(q.hand_off(con, a, "ai"))
        with self.assertRaises(ValueError): triage.set_status(con, a, "paused")


if __name__ == "__main__":
    unittest.main()

class HandOff(unittest.TestCase):
    def test_owner_and_hand_off(self):
        from datastore import aiqueue as q
        self.assertEqual(q.owner({"status": "complete"})[0], "done")
        self.assertEqual(q.owner({"status": "new", "ai_state": "queued"})[0], "ai")
        self.assertEqual(q.owner({"status": "new", "ai_state": "done", "review_state": "needed"})[0], "you")
        self.assertEqual(q.owner({"status": "pending", "phase": "waiting on agency", "ai_state": ""})[0], "agency")
        self.assertEqual(q.owner({"status": "new", "ai_class": "human"})[0], "you")
        con = store.connect(":memory:")
        a = q.add_task(con, "Check the deed against the roll")
        con.execute("UPDATE actions SET ai_state='done', review_state='accepted', ai_result='x' WHERE id=?", (a,))
        self.assertTrue(q.hand_off(con, a, "ai"))
        self.assertEqual(con.execute("SELECT ai_state, review_state, ai_result FROM actions WHERE id=?", (a,)).fetchone(), ("queued", "", "x"))      # queued again, earlier write-up kept
        self.assertFalse(q.hand_off(con, a, "ai"))                                                                                                      # already with the AI
        self.assertTrue(q.hand_off(con, a, "you"))
        self.assertEqual(con.execute("SELECT ai_class, ai_state FROM actions WHERE id=?", (a,)).fetchone(), ("human", ""))


class SendToTriage(unittest.TestCase):
    """Send to triage, from the Evidence page: one review task per item, reopened and queued again on a second send, with an optional note for the AI."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.con = c = store.connect(self.tmp / "datastore" / "case.db"); self.addCleanup(c.close)
        c.execute("INSERT INTO evidence(ev_id,title,collected,content_md,folder) VALUES ('EV-0042','Old board packet','2020-01-01','s','x')")

    def task(self):
        return self.con.execute("SELECT status, ai_state, review_state, next_step FROM actions WHERE ref='DOC-EV-0042'").fetchone()

    def test_send_adds_one_task_asking_for_a_summary_and_next_steps(self):
        r = aiqueue.send_evidence(self.con, "EV-0042", "Check the 2019 vote", "joe")
        self.assertEqual(r["state"], "added"); self.assertEqual(r["ref"], "DOC-EV-0042")
        st, ai, rev, nxt = self.task()
        self.assertEqual((st, ai, rev), ("pending", "queued", ""))   # sent to the AI pass: pending, waiting on it
        self.assertIn("short summary", nxt); self.assertIn("next steps", nxt)
        self.assertEqual(self.con.execute("SELECT body, kind FROM comments WHERE target_id=?", (r["id"],)).fetchall(), [("Check the 2019 vote", "human")])
        self.assertEqual(aiqueue.send_evidence(self.con, "EV-0042")["state"], "already")             # queued: not added twice
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM actions WHERE ref='DOC-EV-0042'").fetchone()[0], 1)
        self.assertEqual(aiqueue.claim(self.con)[0]["investigator_comments"][0]["text"], "Check the 2019 vote")   # the AI is shown the note

    def test_a_reviewed_or_closed_task_is_reopened_and_queued_again(self):
        aid = aiqueue.add_task(self.con, "Review EV-0042", "Read the document text. List, each with ...", source_evidence="EV-0042", ref="DOC-EV-0042")
        self.con.execute("UPDATE actions SET status='complete', ai_state='done', review_state='accepted' WHERE id=?", (aid,))
        r = aiqueue.send_evidence(self.con, "EV-0042", actor="joe")
        self.assertEqual((r["id"], r["state"]), (aid, "queued"))
        st, ai, rev, nxt = self.task()
        self.assertEqual((st, ai, rev), ("pending", "queued", ""))   # sent to the AI pass: pending, waiting on it
        self.assertIn("next steps", nxt)                                                            # older wording brought up to date
        self.assertTrue(self.con.execute("SELECT COUNT(*) FROM action_events WHERE action_id=? AND summary LIKE 'Reopened%'", (aid,)).fetchone()[0])

    def test_an_unknown_item_is_refused(self):
        with self.assertRaises(LookupError):
            aiqueue.send_evidence(self.con, "EV-9999")
