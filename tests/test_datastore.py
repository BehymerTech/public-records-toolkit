import os, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store

SAMPLE = ROOT / "examples" / "sample-case"

class Sample(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = self.tmp / "case.db"
        self.counts = ingest.build(SAMPLE, self.db)
        self.con = sqlite3.connect(self.db)
    def tearDown(self):
        self.con.close(); shutil.rmtree(self.tmp)
    def q(self, sql, *p):
        return self.con.execute(sql, p).fetchall()

    def test_counts(self):
        self.assertEqual(self.counts, {"evidence": 3, "people": 7, "actions": 3, "findings": 2, "claims": 2})

    def test_state_id_splits_same_name(self):
        self.assertEqual(len(self.q("SELECT id FROM entities WHERE name='Jordan Doe'")), 2)

    def test_name_only_joins_unique_person(self):
        # Roe, Casey has one entity; the name-only row attaches to it
        rows = self.q("SELECT id FROM entities WHERE name='Casey Roe'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(self.q("SELECT 1 FROM facts WHERE entity_id=? AND field='role'", rows[0][0])), 2)

    def test_state_id_adopted_by_single_name_only_person(self):
        rows = self.q("SELECT id FROM entities WHERE name='Alex Poe'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.q("SELECT value FROM facts WHERE entity_id=? AND field='state_id'", rows[0][0]), [("ZZ0000009",)])

    def test_never_guess_between_same_name_people(self):
        con = store.connect(self.db)
        eid, basis = store.person(con, "Doe, Jordan", "", "EV-0003")
        self.assertEqual(basis, "name-ambiguous")
        desc = con.execute("SELECT description FROM entities WHERE id=?", (eid,)).fetchone()[0]
        self.assertTrue(desc.startswith("AMBIGUOUS"))
        con.commit(); con.close()

    def test_idempotent(self):
        before = [self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("entities", "facts", "actions", "evidence", "evidence_files")]
        ingest.build(SAMPLE, self.db)
        con = sqlite3.connect(self.db)
        after = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("entities", "facts", "actions", "evidence", "evidence_files")]
        con.close()
        self.assertEqual(before, after)

    def test_foreign_keys_and_ev_refs(self):
        self.assertEqual(self.q("PRAGMA foreign_key_check"), [])
        have = {r[0] for r in self.q("SELECT ev_id FROM evidence")}
        import re
        cited = set()
        for (v,) in self.q("SELECT source_evidence FROM entities UNION ALL SELECT source_evidence FROM facts UNION ALL SELECT source_evidence FROM actions"):
            cited |= set(re.findall(r"EV-\d{4}", v or ""))
        self.assertTrue(cited <= have, cited - have)

    def test_manifests_verify(self):
        for d in (SAMPLE / "evidence" / "items").iterdir():
            self.assertEqual(ingest.verify_manifest(d), [], d.name)

    def test_manifest_catches_tampering(self):
        d = self.tmp / "item"
        shutil.copytree(SAMPLE / "evidence" / "items" / "EV-0001-board-roster", d)
        (d / "content.md").write_text("changed")
        self.assertIn("content.md: hash mismatch", ingest.verify_manifest(d))

class Guards(unittest.TestCase):
    def test_no_case_data_in_repo(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "check_case_data.py")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
    def test_readme_current(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "check_readme.py")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

if __name__ == "__main__":
    unittest.main()

class GuardMessage(unittest.TestCase):
    def test_commit_message_is_checked(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "bl.txt").write_text("secretname\n")
            for text, code in (("Fix sorting\n", 0), ("Example: SecretName was joined\n", 1), ("Call " + "937-555" + "-0100\n", 1)):
                (d / "msg").write_text(text)
                r = subprocess.run([sys.executable, str(ROOT / "tools" / "check_case_data.py"), "--message", str(d / "msg")],
                                   capture_output=True, text=True, env={**os.environ, "PRT_BLOCKLIST": str(d / "bl.txt")})
                self.assertEqual(r.returncode, code, text + r.stdout)
        finally:
            shutil.rmtree(d)
