import sys, tempfile, unittest, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import merge, normalize, store
from datastore.names import normalize_name as nn

class Names(unittest.TestCase):
    def test_display_forms(self):
        cases = {
            "DOE-SMITH, JORDAN": "Jordan Doe-Smith", "Doe-Smith, Jordan": "Jordan Doe-Smith",
            "jordan doe-smith": "Jordan Doe-Smith", "Fenwick Jr., Richard": "Richard Fenwick Jr.",
            "Branch Jr, Ezekiel": "Ezekiel Branch Jr.", "Smith, John, Jr.": "John Smith Jr.", "mcdonald, shawn": "Shawn McDonald",
            "McDonald, Shawn": "Shawn McDonald", "O'BRIEN, mary-jane": "Mary-Jane O'Brien", "Davis II, Lamont": "Lamont Davis II",
            "Smith, J.": "J. Smith", "II, Jordan B. Doe": "Jordan B. Doe II", "Jordan B. Doe II": "Jordan B. Doe II", "Jones": "Jones", "": "",
        }
        for raw, want in cases.items():
            self.assertEqual(nn(raw)[0], want, raw)

    def test_keys_ignore_formatting_but_not_substance(self):
        self.assertEqual(nn("DOE-SMITH, JORDAN")[1], nn("Jordan Doe Smith")[1])
        self.assertEqual(nn("O'Brien, Mary")[1], nn("OBRIEN, MARY")[1])
        self.assertNotEqual(nn("Branch Jr., Ezekiel")[1], nn("Branch, Ezekiel")[1])      # father and son
        self.assertNotEqual(nn("Smith, Jon")[1], nn("Smith, Jonathan")[1])           # no nickname guessing
        self.assertNotEqual(nn("Smith, J.")[1], nn("Smith, John")[1])                    # no initial expansion

class Matching(unittest.TestCase):
    def test_format_variants_join_on_ingest(self):
        con = store.connect(":memory:"); self.addCleanup(con.close)
        a, _ = store.person(con, "ROE, CASEY", evidence="EV-0001")
        b, basis = store.person(con, "Casey Roe", evidence="EV-0002")
        self.assertEqual((a, basis), (b, "name-exact"))
        row = con.execute("SELECT name, raw_name FROM entities").fetchone()
        self.assertEqual(row, ("Casey Roe", "ROE, CASEY"))

    def test_different_ids_still_separate_and_name_only_goes_to_bucket(self):
        con = store.connect(":memory:"); self.addCleanup(con.close)
        a, _ = store.person(con, "Doe, Jane", state_id="ZZ0000001")
        b, _ = store.person(con, "DOE, JANE", state_id="ZZ0000002")
        self.assertNotEqual(a, b)
        c, basis = store.person(con, "jane doe")
        self.assertEqual(basis, "name-ambiguous")
        self.assertNotIn(c, (a, b))

    def test_old_database_is_migrated_in_place(self):
        d = Path(tempfile.mkdtemp())
        try:
            import sqlite3
            con = sqlite3.connect(d / "old.db")
            con.executescript("CREATE TABLE entities (id TEXT PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', source_evidence TEXT NOT NULL DEFAULT '', updated TEXT);"
                              "INSERT INTO entities(id,type,name) VALUES ('a','Person','SMITH, JOHN');")
            con.commit(); con.close()
            con = store.connect(d / "old.db")
            self.assertIn("name_key", {r[1] for r in con.execute("PRAGMA table_info(entities)")})
            con.close()
        finally:
            shutil.rmtree(d)

class Merging(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:")
        c = self.con
        self.a = store.add_entity(c, "Person", "Doe, Jane", evidence="EV-0001")
        self.b = store.add_entity(c, "Person", "Jane Q Doe", evidence="EV-0002")
        store.add_fact(c, self.a, "role", "Teacher", evidence="EV-0001")
        store.add_fact(c, self.b, "role", "Teacher", evidence="EV-0001")                       # same fact on both -> deduplicated
        store.add_fact(c, self.b, "role", "Coach", evidence="EV-0002")
        store.add_fact(c, self.b, "birth_year", "1980")
        self.biz = store.add_entity(c, "Business", "Acme LLC")
        store.add_fact(c, self.biz, "owner", "Jane Q Doe", related=self.b)
        c.execute("INSERT INTO actions(id,ref,kind,title,status,subject_entity_id,loaded_from) VALUES ('x','1','follow_up','t','new',?,'t')", (self.b,))
        c.commit()
        self.addCleanup(c.close)

    def test_merge_moves_everything_and_records_alias(self):
        r = merge.merge(self.con, self.a, [self.b])
        self.assertEqual(r["merged"], 1)
        c = self.con
        self.assertIsNone(c.execute("SELECT 1 FROM entities WHERE id=?", (self.b,)).fetchone())
        self.assertEqual(sorted(x[0] for x in c.execute("SELECT value FROM facts WHERE entity_id=? AND field='role'", (self.a,))), ["Coach", "Teacher"])
        self.assertEqual(c.execute("SELECT related_entity_id FROM facts WHERE entity_id=?", (self.biz,)).fetchone()[0], self.a)
        self.assertEqual(c.execute("SELECT subject_entity_id FROM actions WHERE id='x'").fetchone()[0], self.a)
        self.assertIn("Jane Q Doe", [x[0] for x in c.execute("SELECT value FROM facts WHERE entity_id=? AND field='alias'", (self.a,))])
        self.assertIn("EV-0002", c.execute("SELECT source_evidence FROM entities WHERE id=?", (self.a,)).fetchone()[0])
        # a later load of the old spelling lands on the kept person
        self.assertEqual(store.person(c, "Jane Q Doe")[0], self.a)

    def test_undo_restores_the_other_person(self):
        before = self.con.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        mid = merge.merge(self.con, self.a, [self.b])["merge_ids"][0]
        merge.undo(self.con, mid)
        c = self.con
        self.assertEqual(c.execute("SELECT COUNT(*) FROM facts").fetchone()[0], before)
        self.assertEqual(sorted(x[0] for x in c.execute("SELECT value FROM facts WHERE entity_id=? AND field='role'", (self.b,))), ["Coach", "Teacher"])
        self.assertEqual(c.execute("SELECT subject_entity_id FROM actions WHERE id='x'").fetchone()[0], self.b)
        self.assertEqual(c.execute("SELECT related_entity_id FROM facts WHERE entity_id=?", (self.biz,)).fetchone()[0], self.b)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM facts WHERE field='alias'").fetchone()[0], 0)
        with self.assertRaises(merge.MergeError):
            merge.undo(c, mid)

    def test_refuses_conflicting_identifiers(self):
        store.add_fact(self.con, self.a, "state_id", "ZZ0000001")
        store.add_fact(self.con, self.b, "state_id", "ZZ0000002")
        with self.assertRaises(merge.MergeError):
            merge.merge(self.con, self.a, [self.b])
        self.assertIsNotNone(self.con.execute("SELECT 1 FROM entities WHERE id=?", (self.b,)).fetchone())   # nothing changed

    def test_birth_data_conflicts_and_compatibility(self):
        store.add_fact(self.con, self.a, "birth_date", "1980-05-02")
        self.assertEqual(merge.check(self.con, [self.a, self.b])["conflicts"], [])             # year 1980 matches the full date
        store.add_fact(self.con, self.a, "birth_year", "1975")
        self.assertTrue(merge.check(self.con, [self.a, self.b])["conflicts"])                  # now two years disagree

    def test_only_people_and_at_least_two(self):
        with self.assertRaises(merge.MergeError):
            merge.merge(self.con, self.a, [self.biz])
        with self.assertRaises(merge.MergeError):
            merge.check(self.con, [self.a])

    def test_warnings_when_nothing_confirms_identity(self):
        con = store.connect(":memory:"); self.addCleanup(con.close)
        a = store.add_entity(con, "Person", "Roe, Sam"); b = store.add_entity(con, "Person", "Sam Roe")
        w = merge.check(con, [a, b])["warnings"]
        self.assertEqual(len(w), 2)

class Normalize(unittest.TestCase):
    def test_existing_database_normalized_and_format_variants_joined(self):
        d = Path(tempfile.mkdtemp())
        try:
            import sqlite3
            con = store.connect(d / "case.db")
            for n in ("ROE, CASEY", "Roe, Casey", "Smith, John", "Smith, John", "Doe, Jane", "DOE, JANE"):
                con.execute("INSERT INTO entities(id,type,name) VALUES (?,?,?)", (store.new_id(), "Person", n))
            ids = [r[0] for r in con.execute("SELECT id FROM entities WHERE name IN ('Doe, Jane','DOE, JANE') ORDER BY name")]
            store.add_fact(con, ids[0], "state_id", "ZZ0000001"); store.add_fact(con, ids[1], "state_id", "ZZ0000002")
            con.commit(); con.close()
            out = normalize.run(d / "case.db")
            con = sqlite3.connect(d / "case.db")
            names = sorted(r[0] for r in con.execute("SELECT name FROM entities"))
            self.assertEqual(names, ["Casey Roe", "Jane Doe", "Jane Doe", "John Smith", "John Smith"])   # variants joined; same-raw and conflicting-ID pairs left apart
            self.assertEqual(out["joined"], 1)
            self.assertEqual(normalize.run(d / "case.db")["joined"], 0)                                          # re-running changes nothing
            con.close()
        finally:
            shutil.rmtree(d)

if __name__ == "__main__":
    unittest.main()
