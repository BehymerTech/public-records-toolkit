import json, shutil, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools"))
import ai_sweep
from datastore import aiqueue, caserules, ingest, store, synopsis
from ui.api import synopsis as api

class Synopsis(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        db = self.case / "datastore" / "case.db"; ingest.build(self.case, db); self.con = store.connect(db); self.addCleanup(self.con.close)

    def tasks(self):
        aiqueue.add_task(self.con, "Check the first thing", ref="T-1"); aiqueue.add_task(self.con, "Check the second", ref="T-2")
        return aiqueue.claim(self.con, refs=["T-1", "T-2"])

    def test_starts_with_the_sections_and_keeps_every_version(self):
        self.assertEqual([l for l in synopsis.current(self.con)["body"].splitlines() if l], ["# Summary", "# Primary Investigation Targets", "# Scope"])
        a = synopsis.save(self.con, "# Summary\nOne", 0, "ann"); self.assertEqual(synopsis.save(self.con, "# Summary\nOne\n", a["version"])["version"], a["version"])   # unchanged: no new version
        b = synopsis.save(self.con, "# Summary\nTwo", a["version"], "bob")
        self.assertEqual([(v["body"].strip()[-3:], v["author"]) for v in synopsis.history(self.con)], [("Two", "bob"), ("One", "ann")])
        with self.assertRaises(synopsis.Conflict): synopsis.save(self.con, "late", a["version"])
        for bad in ("x" * 20001, None):
            with self.assertRaises(ValueError): synopsis.save(self.con, bad, b["version"])

    def test_empty_sections_are_not_given_to_the_ai(self):
        self.assertEqual(synopsis.written(synopsis.TEMPLATE), "")
        self.assertEqual(synopsis.written("# Summary\nA case.\n\n# Primary Investigation Targets\n\n# Scope\n- 2024 on\n"), "# Summary\nA case.\n\n# Scope\n- 2024 on")
        self.assertNotIn("CASE SYNOPSIS", ai_sweep.build_prompt(self.case, self.tasks(), ["title"]))

    def test_the_ai_pass_gets_it_once_as_direction_with_withheld_words_blanked(self):
        caserules.add(self.con, "withhold_term", "term", "Secretname")
        synopsis.save(self.con, "# Summary\nThe {odd} case of Secretname and the water board.", 0)
        p = ai_sweep.build_prompt(self.case, self.tasks(), ["title"])
        self.assertEqual(p.count("and the water board."), 1); self.assertIn("The {odd} case of [withheld]", p); self.assertNotIn("Secretname", p)
        self.assertIn("NOT evidence", p); self.assertIn("T-2", p); self.assertIn('is "the investigator"', p)

    def test_api(self):
        routes = {}; r = SimpleNamespace(add=lambda m, p, f: routes.__setitem__((m, p), f)); ctx = SimpleNamespace(case_dir=self.case); api.register(r, ctx)
        put = lambda b: routes[("PUT", r"/api/synopsis")](ctx, None, b)
        s, d = put({"body": "# Summary\nOne", "version": 0}); self.assertEqual(s, 200)
        s, d2 = put({"body": "other", "version": 0}); self.assertEqual((s, d2["current"]["body"]), (409, "# Summary\nOne\n"))
        self.assertEqual(put({"version": d["version"]})[0], 400); self.assertEqual(len(routes[("GET", r"/api/synopsis/history")](ctx, None, None)[1]), 1)

if __name__ == "__main__":
    unittest.main()
