import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import households, store

class SameAddress(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:")
        households._cache.clear()

    def fact(self, eid, field, value, src="EV-0001"):
        store.add_fact(self.con, eid, field, value, evidence=src, loaded_from="test")

    def test_people_and_businesses_at_one_address(self):
        con = self.con
        orla = store.add_entity(con, "Person", "Orla Quennell")
        bram = store.add_entity(con, "Person", "Bram Dunmorrow")
        biz = store.add_entity(con, "Business", "Quennell Music LLC")
        far = store.add_entity(con, "Person", "Ines Varga")
        self.fact(orla, "home_address", "1316 Example Place, Riverton 45406")
        self.fact(bram, "home_address", "1316 EXAMPLE PL RIVERTON OH 45406")
        self.fact(biz, "address_on_filing", "1316 Example Pl., Riverton, Ohio 45406 (agent)")
        self.fact(far, "home_address", "1316 Example Pl, Elsewhere 44101")                    # same street, other ZIP: not the same place
        self.fact(orla, "co_resident", "Wren Ashdown", "EV-0002")
        self.fact(orla, "address_on_filing", "1316 EXAMPLE PLACE, RIVERTON OH 45406-1234")         # the same place written another way: listed once
        con.commit()
        g = households.same_address(con, orla)
        self.assertEqual(len(g), 1)
        self.assertEqual([(o["name"], o["field"]) for o in g[0]["others"]], [("Bram Dunmorrow", "home_address"), ("Quennell Music LLC", "address_on_filing")])
        self.assertEqual([c["value"] for c in g[0]["co_residents"]], ["Wren Ashdown"])
        self.assertEqual(households.same_address(con, far)[0]["others"], [])
        self.assertEqual(households.same_address(con, store.add_entity(con, "Person", "Cato Nemo")), [])

if __name__ == "__main__":
    unittest.main()
