import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import entity_match as em, store

class Match(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)
        for t, n in [("Business", "Harbor Note Club Inc."), ("Business", "Novars Creatives Ltd."), ("Business", "Acme LLC"), ("Business", "Acme Holdings"), ("Business", "North Star Band"), ("Person", "Inc. Harbor Note Club")]:
            store.add_entity(self.con, t, n)

    def names(self, q, **kw):
        return [(x["name"], x["score"]) for x in em.find(self.con, q, **kw)]

    def test_a_different_legal_ending_does_not_keep_names_apart(self):
        self.assertEqual(self.names("Novars Creatives")[0], ("Novars Creatives Ltd.", 1.0))
        self.assertEqual(self.names("Novars Creatives LLC")[0], ("Novars Creatives Ltd.", 1.0))
        self.assertEqual(self.names("Acme Inc")[0], ("Acme LLC", 1.0))
        self.assertEqual([n for n, s in self.names("Harbor Note Club", types=("Business",))], ["Harbor Note Club Inc."])

    def test_spelling_and_extra_words_are_offered_lower_and_unrelated_names_are_not(self):
        self.assertEqual(self.names("Novar Creatives")[0][1], 0.7)
        self.assertEqual(self.names("Acme Holdings Group")[0], ("Acme Holdings", 0.9))
        self.assertEqual(self.names("South Star Band"), [])                  # a different direction is a different name
        self.assertEqual(self.names("Zebra Widgets"), [])

if __name__ == "__main__":
    unittest.main()

class Kinds(unittest.TestCase):
    def test_a_school_district_is_not_the_city_it_is_named_for(self):
        from datastore import entity_match as em
        self.assertEqual(em.score(em.words("Riverton City SD"), em.words("City of Riverton")), (0.0, ""))
        self.assertEqual(em.score(em.words("Riverton City School District"), em.words("Riverton City SD"))[0] > 0, True)
        self.assertEqual(em.score(em.words("First Baptist Church"), em.words("First Baptist"))[0], 0.0)
        self.assertEqual(em.score(em.words("Novars Creatives"), em.words("Novars Creatives Ltd."))[0], 1.0)

class Aliases(unittest.TestCase):
    def setUp(self):
        import tempfile, shutil
        from pathlib import Path
        from datastore import store
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "c.db"); self.store = store
        self.b = store.named(self.con, "Business", "Riverton Public Schools"); self.con.commit()

    def test_a_business_can_carry_aliases_and_they_are_matched_and_resolved(self):
        from datastore import edit, entity_match as em, enrich
        for a in ("RPS", "Riverton City Schools", "Riverton CSD"):
            edit.add_alias(self.con, self.b, a)
        with self.assertRaises(ValueError):
            edit.add_alias(self.con, self.b, "rps")                         # same alias again (case aside)... recorded once
        hit = em.find(self.con, "Riverton City School District")[0]
        self.assertEqual((hit["id"], hit["score"]), (self.b, 1.0)); self.assertIn("Riverton City Schools", hit["why"])
        self.assertEqual(em.find(self.con, "RPS")[0]["id"], self.b)
        self.assertEqual(enrich.resolve(self.con, "Riverton CSD"), (self.b, ""))
        aid = self.con.execute("SELECT id FROM entity_aliases WHERE alias='RPS'").fetchone()[0]
        edit.remove_alias(self.con, self.b, aid)
        self.assertEqual(enrich.resolve(self.con, "RPS")[0], "")

    def test_long_aliases_are_matched_in_documents_but_acronyms_are_not(self):
        from datastore import edit
        from runner import run as runner
        edit.add_alias(self.con, self.b, "RPS"); edit.add_alias(self.con, self.b, "Riverton City Schools")
        names = {x["n"]: x["id"] for x in runner.entity_index(self.con)}
        self.assertEqual(names.get("Riverton City Schools"), self.b); self.assertNotIn("RPS", names)
