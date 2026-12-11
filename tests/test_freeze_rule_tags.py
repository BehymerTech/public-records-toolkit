import shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yaml
from datastore import store, tags

YAML = """# tag rules for this test
tags:
  - id: discipline          # stays
    label: Discipline
    any:
      - fact: {field: category, equals: discipline}
  - id: sweep-teachers
    label: 'Sweep: Teachers'
    color: accent
    any:
      - fact: {field: sweep_group, equals: Teachers}
  - id: sweep-flagged
    label: 'Sweep: flagged'
    important: true
    color: warn
    any:
      - fact: {field: sweep_result, matches: '^FLAGGED'}
  # trailing comment kept
  - id: legal
    label: Court record
    any:
      - fact: {field: court_case}
"""

class Freeze(unittest.TestCase):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.case)
        (self.case / "config").mkdir(); (self.case / "datastore").mkdir()
        (self.case / "config" / "tags.yaml").write_text(YAML)
        con = store.connect(self.case / "datastore" / "case.db")
        self.t1 = store.add_entity(con, "Person", "Pat Teacher"); self.t2 = store.add_entity(con, "Person", "Lee Teacher"); self.f = store.add_entity(con, "Person", "Flo Flagged")
        store.add_fact(con, self.t1, "sweep_group", "Teachers"); store.add_fact(con, self.t2, "sweep_group", "Teachers"); store.add_fact(con, self.f, "sweep_result", "FLAGGED: x")
        tags.apply(con, tags.load_rules(self.case)); con.commit(); con.close()

    def run_cli(self, *a):
        return subprocess.run([sys.executable, str(ROOT / "tools" / "freeze_rule_tags.py"), str(self.case), *a], capture_output=True, text=True)

    def q(self, sql, *a):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try: return con.execute(sql, a).fetchall()
        finally: con.close()

    def test_dry_run_changes_nothing(self):
        r = self.run_cli("--dry-run", "--prefix", "Sweep: ", "sweep-teachers")
        self.assertIn("sweep-teachers -> teachers ('Teachers'): 2 people", r.stdout)
        self.assertEqual(self.q("SELECT COUNT(*) FROM tag_defs WHERE id='sweep-teachers'")[0][0], 1)
        self.assertIn("sweep-teachers", (self.case / "config" / "tags.yaml").read_text())

    def test_tags_become_manual_and_the_rules_go_but_nothing_else_does(self):
        r = self.run_cli("--prefix", "Sweep: ", "sweep-teachers", "sweep-flagged=flagged:Flagged")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.q("SELECT label, source, color FROM tag_defs WHERE id='teachers'"), [("Teachers", "manual", "accent")])
        self.assertEqual(self.q("SELECT label, source, important FROM tag_defs WHERE id='flagged'"), [("Flagged", "manual", 1)])
        self.assertEqual(sorted(self.q("SELECT entity_id, source FROM entity_tags WHERE tag_id='teachers'")), sorted([(self.t1, "manual"), (self.t2, "manual")]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM tag_defs WHERE id LIKE 'sweep-%'")[0][0], 0); self.assertEqual(self.q("SELECT COUNT(*) FROM entity_tags WHERE tag_id LIKE 'sweep-%'")[0][0], 0)
        text = (self.case / "config" / "tags.yaml").read_text()
        self.assertNotIn("sweep", text); self.assertIn("# tag rules for this test", text); self.assertIn("# trailing comment kept", text)
        self.assertEqual([t["id"] for t in yaml.safe_load(text)["tags"]], ["discipline", "legal"])
        # refreshing tags afterwards neither brings the rules back nor removes the manual tags
        con = store.connect(self.case / "datastore" / "case.db"); tags.apply(con, tags.load_rules(self.case)); con.commit(); con.close()
        self.assertEqual(self.q("SELECT COUNT(*) FROM entity_tags WHERE tag_id='teachers'")[0][0], 2)
        self.assertTrue(list((self.case / "datastore").glob("case.db.pre-freeze-rule-tags-*"))); self.assertTrue(list((self.case / "config").glob("tags.yaml.pre-freeze-rule-tags-*")))

    def test_only_rule_tags_can_be_converted(self):
        con = store.connect(self.case / "datastore" / "case.db"); tags.create_manual(con, "mine", "Mine"); con.commit(); con.close()
        self.assertEqual(self.run_cli("mine=other").returncode, 1)
        self.assertEqual(self.run_cli("nope").returncode, 1)

if __name__ == "__main__":
    unittest.main()
