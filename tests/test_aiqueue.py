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

    def test_classify_queues_open_ai_tasks_only_and_is_idempotent(self):
        r = aiqueue.classify_all(self.con)
        self.assertEqual((r["ai"], r["human"], r["queued"]), (2, 1, 1))
        self.assertEqual(self.row("1")[:2], ("ai", "queued")); self.assertEqual(self.row("2")[:2], ("human", "")); self.assertEqual(self.row("3")[:2], ("ai", ""))
        self.assertEqual(aiqueue.classify_all(self.con)["queued"], 0)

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

if __name__ == "__main__":
    unittest.main()
