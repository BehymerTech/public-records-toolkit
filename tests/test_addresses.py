import sqlite3, unittest
from pathlib import Path
from datastore import addresses, store

SCHEMA = Path(__file__).resolve().parent.parent / "datastore" / "schema.sql"

class Addr(unittest.TestCase):
    def db(self):
        con = sqlite3.connect(":memory:"); con.executescript(SCHEMA.read_text()); self.addCleanup(con.close); return con

    def test_normal_form(self):
        n = addresses.normalize
        self.assertEqual(n("12 North Main Street, Springfield 00001")["key"], "12 N MAIN ST|00001")
        self.assertEqual(n("12 N. Main St (agent); other text 9 Elm Rd")["key"], "12 N MAIN ST")
        self.assertEqual(n("P.O. Box 55 Springfield 00001")["key"], "PO BOX 55|00001")
        self.assertEqual(n("Main St")["key"], "")
        self.assertEqual(n("12345 Main Street")["zip"], "")             # a leading five digits is the house number

    def test_named_reuses_the_same_place_and_keeps_different_zips_apart(self):
        con = self.db()
        a = store.named(con, "Address", "5 Sample Dr 00001")
        self.assertEqual(store.named(con, "Address", "5 Sample Drive, Springfield"), a)
        b = store.named(con, "Address", "5 Sample Dr 00002")
        self.assertNotEqual(a, b)
        self.assertNotEqual(store.named(con, "Address", "5 Sample Dr"), None)

    def test_tidy_joins_duplicates_but_not_different_zips(self):
        con = self.db()
        ids = [store.add_entity(con, "Address", n) for n in ("7 Test Ave 00001", "7 Test Avenue", "7 Test Ave 00002", "9 Other Ln")]
        con.commit()
        r = addresses.tidy(con)
        left = sorted(x[0] for x in con.execute("SELECT name FROM entities WHERE type='Address'"))
        self.assertEqual(r["joined"], 0)
        self.assertIn("9 Other Ln", left); self.assertIn("7 Test Ave 00002", left)
        self.assertTrue(r["unsure"])
        self.assertEqual(addresses.tidy(con)["joined"], 0)               # idempotent
        store.add_entity(con, "Address", "7 Test Ave, Springfield"); con.commit()
        self.assertEqual(addresses.tidy(con)["joined"], 1)               # two with no ZIP join each other; the ZIP ones stay apart

if __name__ == "__main__":
    unittest.main()
