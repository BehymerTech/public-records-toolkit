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
