import json, os, shutil, sqlite3, subprocess, sys, tempfile, unittest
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
        self.assertEqual(self.counts, {"evidence": 3, "people": 7, "actions": 3, "findings": 4})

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

class GuardHistory(unittest.TestCase):
    def test_history_scan_finds_a_term_removed_in_a_later_commit(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        g = lambda *a: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.org", *a], capture_output=True, text=True, check=True)
        g("init", "-q")
        (d / "a.txt").write_text("hello\n"); g("add", "."); g("commit", "-qm", "first")
        (d / "a.txt").write_text("Mention of SecretName here\n"); g("commit", "-qam", "second")
        (d / "a.txt").write_text("clean again\n"); g("commit", "-qam", "third")
        (d / "bl.txt").write_text("secretname\n")
        run = lambda *args: subprocess.run([sys.executable, str(ROOT / "tools" / "check_case_data.py"), *args], cwd=d, capture_output=True, text=True,
                                           env={**os.environ, "PRT_BLOCKLIST": str(d / "bl.txt")})
        r = run("--history", "all")
        self.assertEqual(r.returncode, 1, r.stdout)                    # the working tree is clean but history is not
        self.assertNotIn("secretname", r.stdout.lower())
        self.assertEqual(run("--history", "HEAD~2..HEAD~1").returncode, 1)
        self.assertEqual(run("--history", "HEAD~1..HEAD").returncode, 0)

class DataTables(unittest.TestCase):
    def test_load_and_browse(self):
        import tempfile, shutil
        from datastore import tables, store
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        shutil.copytree(Path(__file__).resolve().parent.parent / "examples" / "sample-case", d / "c")
        con = store.connect(d / "c" / "datastore" / "case.db") if (d / "c" / "datastore").exists() else store.connect(d / "case.db")
        self.addCleanup(con.close)
        done, problems = tables.load_config(con, d / "c")
        self.assertEqual((done, problems), ([("vendors", 4)], []))
        meta = {c["name"]: c for c in json.loads(con.execute("SELECT columns_json FROM data_tables WHERE name='vendors'").fetchone()[0])}
        self.assertEqual(list(meta), ["vendor_name", "contract_amount", "year", "notes"])
        self.assertTrue(meta["contract_amount"]["numeric"]); self.assertFalse(meta["vendor_name"]["numeric"])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM t_vendors").fetchone()[0], 4)
        tables.load_config(con, d / "c")                      # reload replaces, never duplicates
        self.assertEqual(con.execute("SELECT COUNT(*) FROM t_vendors").fetchone()[0], 4)
        cfg = d / "c" / "config" / "tables.yaml"
        cfg.write_text(cfg.read_text() + "exclude:\n  - " + json.loads(con.execute("SELECT '\"'||source_path||'\"' FROM data_tables WHERE name='vendors'").fetchone()[0]) + "\n")
        self.assertEqual(tables.load_config(con, d / "c"), ([], []))      # excluded: not loaded, and the copy loaded before is dropped
        self.assertIsNone(con.execute("SELECT 1 FROM sqlite_master WHERE name='t_vendors'").fetchone())
        self.assertIsNone(con.execute("SELECT 1 FROM data_tables WHERE name='vendors'").fetchone())

    def test_a_changed_file_is_reloaded_by_itself_and_a_gone_one_dropped(self):
        import os, shutil, tempfile
        from datastore import tables, store
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d); (d / "config").mkdir(); (d / "datastore").mkdir()
        (d / "a.csv").write_text("x,y\n1,2\n"); (d / "b.csv").write_text("x\n1\n"); db = d / "datastore" / "case.db"
        (d / "config" / "tables.yaml").write_text("tables:\n  - path: '*.csv'\n  - {path: a.csv, title: First list}\n")
        go = lambda: tables.refresh(lambda: store.connect(db), d, min_interval=0)
        def have():
            con = store.connect(db); r = con.execute("SELECT name, title, rows FROM data_tables ORDER BY name").fetchall(); con.close(); return r
        self.assertTrue(go()); self.assertEqual(have(), [("a", "First list", 1), ("b", "b", 1)]); self.assertFalse(go())       # the exact entry gives the title
        (d / "a.csv").write_text("x,y\n1,2\n3,4\n"); os.utime(d / "a.csv", (2_000_000_000, 2_000_000_000)); (d / "b.csv").unlink()
        self.assertTrue(go()); self.assertEqual(have(), [("a", "First list", 2)])
        self.assertEqual((tables.changed(d, "a.csv", "2026-01-01T00:00:00"), tables.changed(d, "b.csv", "2026-01-01T00:00:00")), ("changed", "missing"))

    def test_headers_and_guards(self):
        from datastore import tables
        self.assertEqual(tables.clean_headers(["Name", "name", "", "2024 Total", "A/B"]), ["name", "name_2", "col_3", "c_2024_total", "a_b"])
        import tempfile, shutil
        from datastore import store
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        con = store.connect(d / "x.db"); self.addCleanup(con.close)
        with self.assertRaises(ValueError):
            tables.load_csv(con, d, "../../etc/passwd")

class LinksMigration(unittest.TestCase):
    def test_old_confidence_links_become_status(self):
        import sqlite3, tempfile, shutil
        from datastore import store
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        con = sqlite3.connect(d / "old.db")
        con.executescript("""CREATE TABLE entities(id TEXT PRIMARY KEY, type TEXT, name TEXT, raw_name TEXT DEFAULT '', name_key TEXT DEFAULT '', description TEXT DEFAULT '', source_evidence TEXT DEFAULT '', updated TEXT);
            CREATE TABLE links(id TEXT PRIMARY KEY, a_entity_id TEXT, b_entity_id TEXT, kind TEXT DEFAULT 'associated', confidence TEXT DEFAULT 'unrated', note TEXT DEFAULT '', source_evidence TEXT DEFAULT '', created TEXT);
            INSERT INTO entities(id,type,name) VALUES ('a','Person','A'),('b','Person','B');
            INSERT INTO links(id,a_entity_id,b_entity_id,confidence,note) VALUES ('1','a','b','high','n1'),('2','a','b','medium',''),('3','a','b','low','');""")
        con.commit(); con.close()
        c = store.connect(d / "old.db"); self.addCleanup(c.close)
        self.assertEqual(dict(c.execute("SELECT id, status FROM links")), {"1": "confirmed", "2": "self_reported", "3": "unverified"})
        self.assertEqual(c.execute("SELECT basis FROM links WHERE id='1'").fetchone()[0], "n1")
        self.assertNotIn("confidence", [r[1] for r in c.execute("PRAGMA table_info(links)")])


    def test_a_links_table_that_refuses_rumored_is_upgraded_and_keeps_its_rows(self):
        import sqlite3, tempfile, shutil
        from datastore import store
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        c = store.connect(d / "case.db")
        c.execute("INSERT INTO entities(id,type,name) VALUES ('a','Person','A'),('b','Person','B')")
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name='links'").fetchone()[0].replace(",'rumored'", "")   # the table as an older version made it
        c.execute("PRAGMA foreign_keys=OFF"); c.execute("DROP TABLE links"); c.execute(sql)
        c.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis) VALUES ('1','a','b','knows','confirmed','a record')"); c.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO links(id,a_entity_id,b_entity_id,status) VALUES ('2','a','b','rumored')")
        c.close()
        c = store.connect(d / "case.db"); self.addCleanup(c.close)
        c.execute("INSERT INTO links(id,a_entity_id,b_entity_id,status,basis) VALUES ('2','a','b','rumored','a coworker said so')")
        self.assertEqual(dict(c.execute("SELECT id, status FROM links")), {"1": "confirmed", "2": "rumored"})
        self.assertEqual(c.execute("SELECT kind, basis FROM links WHERE id='1'").fetchone(), ("knows", "a record"))

class GuardAllowlist(unittest.TestCase):
    def test_allowed_strings_are_excused_but_nothing_else_on_the_line(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import check_case_data as g
        allowed = ["https://example.org/Acme-Corp/tool"]
        self.assertEqual(g.scrub("clone https://example.org/Acme-Corp/tool now", allowed).split(), ["clone", "now"])
        self.assertIn("acme-corp", g.scrub("https://example.org/Acme-Corp/tool and Acme-Corp elsewhere", allowed).lower())
        self.assertEqual(g.scrub("nothing here", allowed), "nothing here")
