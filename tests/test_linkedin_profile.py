import json, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import run as runner

PF = ROOT / "connectors" / "tools" / "linkedin-profile"
FE = ROOT / "connectors" / "tools" / "file-evidence"
sys.path.insert(0, str(PF))
import evhelp
import fetch as pf

# Synthetic text shaped like a real OCR of a LinkedIn page: icon junk before titles, "Present" glued onto a title, a grouped employer with
# per-role dates, a stray all-caps employer, a headline that has gone stale against the job list.
GROUPED = """jin} Q 'mlooking for. ad fai i=] (>) CB =
Home Network Jobs Messaging Notifications. More w
SY- Pat Example
Director of Operations
-/- Riverbend City Schools

Pat Example s*/#e"
Assistant Director of Operations at Riverbend City
Schools {B Example State University
Riverbend Area - Contact info
66 connections
About
I am a planner.
Activity
68 followers
Experience
Riverbend City Schools
ZY Fulltime 1 yr 3 mos
Riverbend, Ohio, United States - On-site
Executive Director of Operations Present
Jul 2026 - Present - 6 mos
Role Summary... more
® Leadership, Planning and +1 skill
Director of Operations
Oct 2025 - Jun 2026 - 9 mos
Role Summary
\\. Assistant Director of Operations
> riverbend City Schools - Full-time
Oct 2024- Jul 2025 - 10 mos
Riverbend Area - On-site
Facilities Specialist
| NORTHFIELD-LAKE CITY SCHOOL DISTRICT : Full-time
Feb 2017 - Oct 2024-7 yrs 9 mos
On-site
Education
Example State University
"""
SOLO = """Lee Sample
Township Administrator at Maple Township
Contact info
500+ connections
Experience
Township Administrator
Maple Township · Full-time
Jun 2012 - Present · 14 yrs 6 mos
Clerk
Smalltown Village · Part-time
Jan 2008 - May 2012 · 4 yrs 5 mos
"""
NAME = "www.linkedin.com_in_pat-example-0b000000_.png"

class Parse(unittest.TestCase):
    def test_grouped_employer_and_noisy_ocr(self):
        d = pf.parse(GROUPED, NAME)
        self.assertEqual((d["name"], d["connections"], d["followers"]), ("Pat Example", 66, 68))
        self.assertEqual(d["profile"], "linkedin.com/in/pat-example-0b000000/")
        self.assertEqual([(j["title"], j["employer"], j["start"], j["end"], j["current"]) for j in d["jobs"]], [
            ("Executive Director of Operations", "Riverbend City Schools", "2026-07", "", True),
            ("Director of Operations", "Riverbend City Schools", "2025-10", "2026-06", False),
            ("Assistant Director of Operations", "Riverbend City Schools", "2024-10", "2025-07", False),
            ("Facilities Specialist", "Northfield-Lake City School District", "2017-02", "2024-10", False)])

    def test_a_stale_headline_is_a_warning_not_a_fix(self):
        d = pf.parse(GROUPED, NAME)
        self.assertEqual(d["headline"], "Assistant Director of Operations at Riverbend City Schools")
        self.assertEqual(len(d["warnings"]), 1)
        self.assertIn("does not match the current job", d["warnings"][0])
        self.assertEqual(pf.parse(SOLO, "linkedin.com_in_lee-sample-12ab34cd")["warnings"], [])

    def test_a_township_administrator_since_june_2012_is_read_as_a_current_job_dated_2012_06(self):
        d = pf.parse(SOLO, "www.linkedin.com_in_lee-sample-12ab34cd_.png")
        first = d["jobs"][0]
        self.assertEqual((first["title"], first["employer"], first["start"], first["current"]), ("Township Administrator", "Maple Township", "2012-06", True))
        self.assertEqual(d["connections"], 500)

    def test_writes_nothing_when_unsure(self):
        self.assertIsNone(pf.parse(GROUPED, "memo.png"))                                   # no profile address in the name
        self.assertIsNone(pf.parse(GROUPED, "www.linkedin.com_in_someone-else-0b000000_.png"))   # the named person is not on the page
        d = pf.parse(GROUPED.replace("Experience", "Résumé"), NAME)                          # no Experience section: the header (counts, headline) is kept, no jobs invented
        self.assertEqual((d["jobs"], d["connections"]), ([], 66))
        self.assertIsNone(pf.parse("Pat Example\nExperience\nnothing dated here", NAME))   # no dated jobs
        self.assertIsNone(pf.parse("Date  Doc\n10/10/2017 201700000001 ARTICLES", "a.pdf"))  # another kind of document

    def test_slug_name(self):
        self.assertEqual(pf.slug_name("www.linkedin.com_in_kaylin-tamsey-0b000000_.png"), ("kaylin tamsey", "kaylin-tamsey-0b000000"))
        self.assertEqual(pf.slug_name("https://www.linkedin.com/in/lee-sample/")[0], "lee sample")
        self.assertEqual(pf.slug_name("report.pdf"), (None, None))

class Step(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "work"; (self.work / "text").mkdir(parents=True)

    def run_step(self, text, fname=NAME):
        (self.work / "text" / "a.txt").write_text(text)
        p = subprocess.run([sys.executable, "fetch.py"], cwd=PF, input=json.dumps({"file": f"/x/{fname}", "work_dir": str(self.work)}), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        f = self.work / "linkedin_profile.json"
        return json.loads(f.read_text())["profiles"][0] if f.exists() else None

    def test_step_writes_the_json_and_skips_other_documents(self):
        self.assertEqual(len(self.run_step(GROUPED)["jobs"]), 4)
        (self.work / "linkedin_profile.json").unlink()
        self.assertIsNone(self.run_step("Date Doc\n10/10/2017 201700000001 ARTICLES", "a.pdf"))

    def test_jobs_become_dated_employment_facts_on_the_named_person_and_reruns_add_nothing(self):
        case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case); ingest.build(case, case / "datastore" / "case.db")
        self.run_step(GROUPED)
        (case / "dropbox" / "processing").mkdir(parents=True, exist_ok=True); png = case / "dropbox" / "processing" / NAME; png.write_bytes(b"\x89PNG\r\n")
        runner.run(FE, case, {"file": str(png), "work_dir": str(self.work)})
        con = sqlite3.connect(case / "datastore" / "case.db")
        try:
            q = "SELECT f.date, f.value FROM facts f JOIN entities e ON e.id=f.entity_id WHERE e.name='Pat Example' AND f.field='employment' ORDER BY f.date"
            rows = con.execute(q).fetchall()
            self.assertEqual(rows[0], ("2017-02-01", "Facilities Specialist, Northfield-Lake City School District (Feb 2017 – Oct 2024)"))
            self.assertEqual(rows[-1][1], "Executive Director of Operations, Riverbend City Schools (Jul 2026 – present)")
            self.assertEqual(len(rows), 4)
            one = lambda f: con.execute("SELECT f.value, f.note FROM facts f JOIN entities e ON e.id=f.entity_id WHERE e.name='Pat Example' AND f.field=?", (f,)).fetchall()
            self.assertEqual([v for v, _ in one("linkedin_connections")], ["66"])
            self.assertIn("self-reported", one("employment")[0][1])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM facts WHERE field='linkedin_headline'").fetchone()[0], 1)
        finally:
            con.close()
        n = lambda: sqlite3.connect(case / "datastore" / "case.db").execute("SELECT COUNT(*) FROM facts WHERE field!='mention'").fetchone()[0]       # a rerun registers the file again, so it may note the now-known name as a mention
        before = n(); runner.run(FE, case, {"file": str(png), "work_dir": str(self.work)})
        self.assertEqual(n(), before)

    def test_an_exact_name_attaches_silently_and_a_close_name_asks_for_one_identity_check(self):
        case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case); ingest.build(case, case / "datastore" / "case.db")
        con = sqlite3.connect(case / "datastore" / "case.db"); con.close()
        from datastore import store
        c = store.connect(case / "datastore" / "case.db"); store.person(c, "Pat A. Example"); c.commit(); c.close()     # a near neighbour, not an exact match
        self.run_step(GROUPED)
        (case / "dropbox" / "processing").mkdir(parents=True, exist_ok=True); png = case / "dropbox" / "processing" / NAME; png.write_bytes(b"\x89PNG\r\n")
        runner.run(FE, case, {"file": str(png), "work_dir": str(self.work)})
        from datastore import intake
        con = store.connect(case / "datastore" / "case.db")
        try:
            ids = lambda: con.execute("SELECT title FROM actions WHERE loaded_from='ai-queue' AND ref LIKE 'ID-%'").fetchall()
            self.assertEqual(ids(), [])                                                 # the new record waits in the new-records review, which names its neighbour
            held = [r for r in intake.pending(con) if r["name"] == "Pat Example"]
            self.assertTrue(any("close to Pat A. Example" in x for x in held[0]["hints"]))
            intake.decide(con, [held[0]["id"]], "keep"); con.commit()                  # kept: now the one identity check opens
            tasks = ids()
            self.assertEqual(len(tasks), 1); self.assertIn("Pat A. Example", tasks[0][0])
        finally:
            con.close()
        c = store.connect(case / "datastore" / "case.db"); c.execute("DELETE FROM actions WHERE loaded_from='ai-queue'"); c.commit(); c.close()
        (self.work / "linkedin_profile.json").unlink(); self.run_step(GROUPED)
        runner.run(FE, case, {"file": str(png), "work_dir": str(self.work)})                  # now "Pat Example" exists exactly: nothing to ask
        con = sqlite3.connect(case / "datastore" / "case.db")
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='ai-queue'").fetchone()[0], 0)
        finally:
            con.close()

    def test_evidence_text_flags_the_headline_conflict(self):
        case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case); ingest.build(case, case / "datastore" / "case.db")
        self.run_step(GROUPED)
        (case / "dropbox" / "processing").mkdir(parents=True, exist_ok=True); png = case / "dropbox" / "processing" / NAME; png.write_bytes(b"\x89PNG\r\n")
        out = runner.run(FE, case, {"file": str(png), "work_dir": str(self.work)})
        md = evhelp.read(out["folder"], "content.md")
        self.assertIn("Profile warning", md)
        self.assertIn("close but not exact name match", md); self.assertNotIn("Pay records", md)      # a profile is not a pay list

if __name__ == "__main__":
    unittest.main()
