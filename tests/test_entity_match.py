import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import entity_match as em, store

class Match(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)
        for t, n in [("Business", "Quarter Note Club Inc."), ("Business", "Ohexas Creatives Ltd."), ("Business", "Acme LLC"), ("Business", "Acme Holdings"), ("Business", "North Star Band"), ("Person", "Inc. Quarter Note Club")]:
            store.add_entity(self.con, t, n)

    def names(self, q, **kw):
        return [(x["name"], x["score"]) for x in em.find(self.con, q, **kw)]

    def test_a_different_legal_ending_does_not_keep_names_apart(self):
        self.assertEqual(self.names("Ohexas Creatives")[0], ("Ohexas Creatives Ltd.", 1.0))
        self.assertEqual(self.names("Ohexas Creatives LLC")[0], ("Ohexas Creatives Ltd.", 1.0))
        self.assertEqual(self.names("Acme Inc")[0], ("Acme LLC", 1.0))
        self.assertEqual([n for n, s in self.names("Quarter Note Club", types=("Business",))], ["Quarter Note Club Inc."])

    def test_spelling_and_extra_words_are_offered_lower_and_unrelated_names_are_not(self):
        self.assertEqual(self.names("Ohexa Creatives")[0][1], 0.7)
        self.assertEqual(self.names("Acme Holdings Group")[0], ("Acme Holdings", 0.9))
        self.assertEqual(self.names("South Star Band"), [])                  # a different direction is a different name
        self.assertEqual(self.names("Zebra Widgets"), [])

if __name__ == "__main__":
    unittest.main()
