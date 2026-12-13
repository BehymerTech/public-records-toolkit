import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import store

class NamedAlias(unittest.TestCase):
    def test_a_business_name_that_was_joined_in_does_not_come_back(self):
        con = store.connect(":memory:")
        kept = store.named(con, "Business", "Example Club, Inc.")
        store.add_alias(con, kept, "Example Club", source="merge")
        self.assertEqual(store.named(con, "Business", "Example Club"), kept)
        self.assertEqual(store.named(con, "Business", "example club"), kept)
        self.assertNotEqual(store.named(con, "Business", "Other Club"), kept)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entities WHERE type='Business'").fetchone()[0], 2)

if __name__ == "__main__":
    unittest.main()
