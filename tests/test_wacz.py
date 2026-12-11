import json, shutil, sqlite3, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import run as runner
import importlib.util

def load(name, rel):                      # every connector's entry point is called fetch.py, so load each by path under its own name
    spec = importlib.util.spec_from_file_location(name, ROOT / "connectors" / "tools" / rel / "fetch.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
ocr_fetch, li = load("ocr_fetch", "pdf-ocr"), load("li_fetch", "linkedin-profile")

# What a browser capture records is the page's rendered text: clean lines, no OCR noise; the main profile page and its "details/experience" page are separate pages.
MAIN = """Pat Example
She/Her
Assistant Director of Operations at Riverbend City Schools
Riverbend Area · Contact info
66 connections
68 followers
Experience
Riverbend City Schools
Full-time · 1 yr 3 mos
Executive Director of Operations
Executive Director of Operations
Jul 2026 - Present · 6 mos
Riverbend, Ohio, United States · On-site
Education
Example State University
"""
DETAILS = """Pat Example
Experience
Riverbend City Schools
Full-time · 1 yr 3 mos
Executive Director of Operations
Jul 2026 - Present · 6 mos
Director of Operations
Oct 2025 - Jun 2026 · 9 mos
Facilities Specialist
Northfield City Schools · Full-time
Feb 2017 - Oct 2024 · 7 yrs 9 mos
Show all
"""

def make_wacz(path, pages):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("pages/pages.jsonl", "\n".join([json.dumps({"format": "json-pages-1.0", "id": "pages", "hasText": True})] + [json.dumps(p) for p in pages]))
        z.writestr("archive/data.warc.gz", b"not read by the step")
        z.writestr("datapackage.json", "{}")

PAGES = [{"title": "Pat Example | LinkedIn", "url": "https://www.linkedin.com/in/pat-example-0a004991/", "ts": "2026-12-11T10:00:00Z", "text": MAIN},
         {"title": "Experience", "url": "https://www.linkedin.com/in/pat-example-0a004991/details/experience/", "ts": "2026-12-11T10:01:00Z", "text": DETAILS},
         {"title": "Example Club", "url": "https://example.org/club", "ts": "2026-12-11T10:02:00Z", "text": "Example Club\\nFounded 2001"}]

class WaczText(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.wacz = self.tmp / "capture.wacz"; make_wacz(self.wacz, PAGES)

    def test_pages_come_out_headed_by_address_title_and_time_without_opening_the_archive(self):
        pages, methods, w = ocr_fetch.extract(self.wacz)
        self.assertEqual((len(pages), methods, w), (3, None, []))
        self.assertTrue(pages[0].startswith("URL: https://www.linkedin.com/in/pat-example-0a004991/\nTitle: Pat Example | LinkedIn\nCaptured: 2026-12-11T10:00:00Z\n\nPat Example"))

    def test_a_page_with_no_recorded_text_is_reported_and_a_non_wacz_zip_is_refused(self):
        make_wacz(self.wacz, [{"title": "t", "url": "https://example.org/", "ts": "x"}])
        self.assertIn("no recorded text", ocr_fetch.extract(self.wacz)[2][0])
        bad = self.tmp / "bad.wacz"; bad.write_bytes(b"nope")
        with self.assertRaises(SystemExit): ocr_fetch.extract(bad)
        with zipfile.ZipFile(self.tmp / "nopages.wacz", "w") as z: z.writestr("x", "y")
        with self.assertRaises(SystemExit): ocr_fetch.extract(self.tmp / "nopages.wacz")

    def test_step_writes_text_and_summary(self):
        work = self.tmp / "work"; work.mkdir()
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "pdf-ocr", input=json.dumps({"file": str(self.wacz), "work_dir": str(work)}), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads((work / "summary.json").read_text())["pages"], 3)
        self.assertIn("Executive Director of Operations", (work / "text" / "capture.txt").read_text())

class WaczProfile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.wacz = self.tmp / "capture.wacz"; make_wacz(self.wacz, PAGES)
        self.work = self.tmp / "work"; self.work.mkdir()
        subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "pdf-ocr", input=json.dumps({"file": str(self.wacz), "work_dir": str(self.work)}), capture_output=True, text=True, check=True)

    def test_the_person_comes_from_the_captured_address_and_the_two_pages_join_into_one_profile(self):
        profs = li.profiles_in((self.work / "text" / "capture.txt").read_text(), "capture.wacz")
        self.assertEqual(len(profs), 1)
        p = profs[0]
        self.assertEqual((p["name"], p["profile"], p["connections"], p["followers"]), ("Pat Example", "linkedin.com/in/pat-example-0a004991/", 66, 68))
        self.assertEqual([(j["title"], j["employer"], j["start"], j["end"]) for j in p["jobs"]], [
            ("Executive Director of Operations", "Riverbend City Schools", "2026-07", ""), ("Director of Operations", "Riverbend City Schools", "2025-10", "2026-06"),
            ("Facilities Specialist", "Northfield City Schools", "2017-02", "2024-10")])
        self.assertEqual(len(p["warnings"]), 1)                                            # the headline is stale against the job list

    def test_end_to_end_a_wacz_becomes_evidence_and_employment_facts(self):
        case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case); ingest.build(case, case / "datastore" / "case.db")
        subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "linkedin-profile", input=json.dumps({"file": str(self.wacz), "work_dir": str(self.work)}), capture_output=True, text=True, check=True)
        (case / "dropbox" / "processing").mkdir(parents=True, exist_ok=True); w = case / "dropbox" / "processing" / "capture.wacz"; shutil.copy(self.wacz, w)
        out = runner.run(ROOT / "connectors" / "tools" / "file-evidence", case, {"file": str(w), "work_dir": str(self.work)})
        con = sqlite3.connect(case / "datastore" / "case.db")
        try:
            n = con.execute("SELECT COUNT(*) FROM facts f JOIN entities e ON e.id=f.entity_id WHERE e.name='Pat Example' AND f.field='employment'").fetchone()[0]
            self.assertEqual(n, 3)
            self.assertTrue((Path(out["folder"]) / "originals" / "capture.wacz").exists())
        finally:
            con.close()

if __name__ == "__main__":
    unittest.main()
