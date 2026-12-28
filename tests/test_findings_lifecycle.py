import csv, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import json, sqlite3
from datastore import findings, store

class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.csv = self.tmp / "findings.csv"
        with open(self.csv, "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["name", "category", "status", "issue"])
            for n, st in (("Ann Lee", "open"), ("Bob Fox", "watch"), ("Cy Poe", "open")):
                w.writerow([n, "note", st, "issue of " + n])
        findings.import_csv(self.con, self.csv)
        self.ids = dict(self.con.execute("SELECT e.name, f.id FROM findings f JOIN entities e ON e.id=f.entity_id"))

    def status(self, name):
        return self.con.execute("SELECT status, status_manual FROM findings WHERE id=?", (self.ids[name],)).fetchone()

    def test_words_from_a_file_become_one_of_the_statuses_and_are_kept_as_a_note(self):
        q = lambda n: self.con.execute("SELECT status, status_note, ref FROM findings WHERE id=?", (self.ids[n],)).fetchone()
        self.assertEqual((q("Ann Lee"), q("Bob Fox")), (("open", "", "F-0001"), ("open", "watch", "F-0002")))
        for word, cat, want in (("draft", "", ("tip", "draft")), ("ok", "note", ("cleared", "ok")), ("closed", "not-needed", ("cleared", "closed")), ("Resolved", "", ("closed", "Resolved")), ("", "", ("open", "")), ("Open", "", ("open", ""))):
            self.assertEqual(findings.canon(word, cat), want)

    def test_one_and_many_change_history_is_kept_and_unchanged_ones_are_not_logged(self):
        r = findings.set_status(self.con, list(self.ids.values()), "closed", "pat")
        self.assertEqual((r["changed"], r["unchanged"], r["missing"]), (3, 0, [])); self.assertEqual(self.status("Ann Lee"), ("closed", 1))
        r = findings.set_status(self.con, [self.ids["Ann Lee"], "no-such"], "closed")
        self.assertEqual((r["changed"], r["unchanged"], r["missing"]), (0, 1, ["no-such"]))
        findings.set_status(self.con, [self.ids["Ann Lee"]], "cleared")
        h = findings.history(self.con, self.ids["Ann Lee"])
        self.assertEqual([(x["changes"]["status"], x["actor"]) for x in h], [(["closed", "cleared"], ""), (["open", "closed"], "pat")])

    def test_bad_input_is_refused(self):
        for ids, st in (([self.ids["Ann Lee"]], ""), ([self.ids["Ann Lee"]], "watch"), ([], "open"), (["a"] * 1 + [str(i) for i in range(501)], "open")):
            with self.assertRaises(ValueError): findings.set_status(self.con, ids, st)

    def test_a_reload_of_the_source_file_keeps_a_status_set_by_hand_and_updates_the_rest(self):
        findings.set_status(self.con, [self.ids["Ann Lee"]], "cleared")
        with open(self.csv, "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["name", "category", "status", "issue"])
            for n in ("Ann Lee", "Bob Fox", "Cy Poe"):
                w.writerow([n, "note", "reloaded", "issue of " + n])
        findings.import_csv(self.con, self.csv)
        self.assertEqual(self.status("Ann Lee"), ("cleared", 1)); self.assertEqual(self.status("Bob Fox"), ("open", 0))
        findings.edit(self.con, self.ids["Bob Fox"], {"detail": "mine"}); findings.import_csv(self.con, self.csv)
        self.assertEqual(self.con.execute("SELECT detail FROM findings WHERE id=?", (self.ids["Bob Fox"],)).fetchone()[0], "mine")          # text a person changed is not overwritten

class Upgrade(unittest.TestCase):
    def test_a_case_with_claims_gets_one_list_and_loses_nothing(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True); db = tmp / "case.db"
        con = store.connect(db); who = store.add_entity(con, "Person", "Ann Lee"); con.commit()
        con.executescript("""PRAGMA foreign_keys=OFF; DROP TABLE finding_support; DROP TABLE finding_edits; DROP TABLE findings;
            CREATE TABLE findings (id TEXT PRIMARY KEY, entity_id TEXT REFERENCES entities(id), category TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT '', issue TEXT NOT NULL DEFAULT '',
              detail TEXT NOT NULL DEFAULT '', notified TEXT NOT NULL DEFAULT '', source_evidence TEXT NOT NULL DEFAULT '', tier TEXT NOT NULL DEFAULT '', record_ref TEXT NOT NULL, updated TEXT, loaded_from TEXT NOT NULL DEFAULT '', UNIQUE (loaded_from, record_ref));
            CREATE TABLE finding_history (id TEXT PRIMARY KEY, finding_id TEXT, changed_at TEXT, old_status TEXT, new_status TEXT, how TEXT);
            CREATE TABLE claims (id TEXT PRIMARY KEY, ref TEXT, claim TEXT, status TEXT, confidence TEXT, tier TEXT DEFAULT '', subject_entity_id TEXT REFERENCES entities(id), source_evidence TEXT DEFAULT '', basis TEXT DEFAULT '', result TEXT DEFAULT '',
              derived_from TEXT DEFAULT '', created TEXT, updated TEXT, loaded_from TEXT DEFAULT '');
            CREATE TABLE claim_findings (claim_id TEXT REFERENCES claims(id) ON DELETE CASCADE, finding_id TEXT REFERENCES findings(id) ON DELETE CASCADE, created TEXT);
            CREATE TABLE claim_history (id INTEGER PRIMARY KEY AUTOINCREMENT, claim_id TEXT REFERENCES claims(id) ON DELETE CASCADE, changed_at TEXT, actor TEXT, changes TEXT);
            INSERT INTO findings(id,status,category,issue,record_ref) VALUES ('f1','verify','credential-gap','late','a'),('f2','closed','not-needed','fine','b');
            INSERT INTO finding_history VALUES ('h','f1','2026-01-02T03:04:05','open','verify','ui');
            INSERT INTO claims(id,ref,claim,status,confidence,basis,source_evidence,loaded_from) VALUES ('c1','C-0001','A tip','draft','low','','','ui'),('c2','C-0002','Shown','supported','high','minutes','EV-0001','ui');
            INSERT INTO claim_findings VALUES ('c2','f1','2026-01-01'); INSERT INTO claim_history(claim_id,changed_at,actor,changes) VALUES ('c1','2026-01-03 10:00','pat','{"claim": ["A", "A tip"]}');
            INSERT INTO comments(id,target_type,target_id,body,created) VALUES ('m','claim','c1','who said it?','2026-01-01');""")
        con.execute("UPDATE claims SET subject_entity_id=? WHERE id='c1'", (who,)); con.commit(); con.close()
        for _ in range(2):                                                                                           # opening it again changes nothing more
            con = store.connect(db)
            got = con.execute("SELECT id, ref, status, status_note, confidence, basis, entity_id FROM findings ORDER BY id").fetchall()
            self.assertEqual(got, [("c1", "C-0001", "tip", "", "low", "", who), ("c2", "C-0002", "supported", "", "high", "minutes", None), ("f1", "F-0001", "open", "verify", "unrated", "", None), ("f2", "F-0002", "cleared", "closed", "unrated", "", None)])
            self.assertEqual(con.execute("SELECT finding_id, rests_on FROM finding_support").fetchall(), [("c2", "f1")])
            self.assertEqual(con.execute("SELECT target_type FROM comments WHERE id='m'").fetchone()[0], "finding")
            self.assertEqual((findings.history(con, "c1")[0]["changes"], findings.history(con, "f1")[0]["changes"]), ({"issue": ["A", "A tip"]}, {"status": ["open", "verify"]}))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'claim%' OR name='finding_history'").fetchone()[0], 0)
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), []); con.close()

if __name__ == "__main__":
    unittest.main()
