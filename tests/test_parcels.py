import io, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import aiqueue, parcels, store

HEAD = 'TXYR,"PARCELID      ","PARCELLOCATION          ","OWNERNAME1     ","OWNERNAME2     ","MAILINGNAME1","PADDR1","PADDR2","PADDR3","CLS ","LUC ",ASMTTOTAL,"SALESDTE ","PRICE   ","PARCEL LOCATION ZIP","CITY/TOWNSHIP"'
ROWS = ['2026,"X00 00001 0002","100 SAMPLE CT      ","ROE CASEY A","","ROE CASEY A","100 SAMPLE CT","","RIVERTON OH 45406","R   ","510 ",000000211530.00,"25-SEP-20","143000","45406","RIVERTON"',
        '2026,"X00 00002 0001","200 EXAMPLE CT        ","DOE JORDAN Q","","DOE","PO BOX 5","","RIVERTON OH 45401","R   ","510 ",000000179820.00,"","","45406","RIVERTON"',
        '2026,"X00 00002 0002","200 EXAMPLE CT        ","POE ALEX","","POE","200 EXAMPLE CT","","RIVERTON OH 45406","R   ","510 ",000000100000.00,"","","45406","RIVERTON"']

class Parcels(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"
        raw = self.case / "investigation" / "evidence" / "raw-collections" / "county-property-x" / "Taxroll"; raw.mkdir(parents=True)
        with zipfile.ZipFile(raw / "TAXROLL_20261206.zip", "w") as z:
            z.writestr("TAXROLL_20261206.csv", ("\n".join([HEAD] + ROWS) + "\n").encode("cp1252"))
        (self.case / "datastore").mkdir()
        self.built = parcels.build(self.case)
        self.con = parcels.open_index(self.case); self.addCleanup(self.con.close)

    def test_the_newest_roll_is_read_into_a_searchable_index_without_touching_the_case(self):
        self.assertEqual(self.built["rows"], 3)
        self.assertFalse((self.case / "datastore" / "case.db").exists())
        p = parcels.lookup_address(self.con, "100 Sample Court, Riverton OH 45406")[0]
        self.assertEqual((p["owner"], p["parcel_id"], p["sale_date"], p["sale_price"]), ("ROE CASEY A", "X00 00001 0002", "2020-09-25", 143000.0))
        self.assertIn("county tax roll 2026", parcels.describe(p))
        self.assertEqual(len(parcels.lookup_address(self.con, "200 Example Ct")), 2)                  # two parcels at one address are both returned
        self.assertEqual(parcels.lookup_address(self.con, "100 Sample Ct 45999"), [])             # a different ZIP is a different place
        self.assertEqual([x["parcel_id"] for x in parcels.lookup_owner(self.con, "Casey Roe")], ["X00 00001 0002"])

    def test_addresses_are_found_in_text_and_given_to_the_ai_with_what_the_roll_says(self):
        self.assertEqual(parcels.addresses_in("Home: 100 Sample Ct., Riverton; office 12 N. Main Street"), ["100 SAMPLE CT", "12 N MAIN ST"])
        con = store.connect(self.case / "datastore" / "case.db")
        con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-0001','Filing','x','')")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f','EV-0001','text/1.txt','text','Residence: 100 Sample Ct, Riverton OH 45406')")
        con.commit()
        out = aiqueue._county_records(con, ["EV-0001"])
        self.assertEqual(out[0]["address"], "100 SAMPLE CT"); self.assertIn("ROE CASEY A", out[0]["parcels"][0])
        self.assertEqual(aiqueue._county_records(con, []), [])
        con.close()

    def test_case_addresses_are_compared_with_the_roll(self):
        con = store.connect(self.case / "datastore" / "case.db")
        a = store.named(con, "Address", "100 Sample Ct, Riverton 45406"); store.add_fact(con, a, "parcel_owner", "Roe Casey")
        b = store.named(con, "Address", "200 Example Ct, Riverton 45406"); store.add_fact(con, b, "parcel_owner", "Some Body")
        con.commit()
        rows = {r["address"].split(",")[0]: r["agrees"] for r in parcels.compare_case(con, self.con)}
        self.assertEqual(rows, {"100 Sample Ct": True, "200 Example Ct": False})
        con.close()

if __name__ == "__main__":
    unittest.main()

class Enrich(Parcels):
    def test_new_addresses_are_checked_once_and_recorded_with_the_roll_as_source(self):
        from datastore import employment
        con = store.connect(self.case / "datastore" / "case.db")
        a = store.named(con, "Address", "100 Sample Ct, Riverton 45406"); store.add_fact(con, a, "parcel_owner", "Some Body")
        b = store.named(con, "Address", "9 Nowhere Rd, Riverton 45401"); con.commit()
        done = employment.refresh_and_tag(con, self.case)
        self.assertEqual(done["county_roll"], {"checked": 2, "matched": 1, "unmatched": 1, "differs": 1})
        f = {(r[0], r[1]) for r in con.execute("SELECT field, value FROM facts WHERE entity_id=?", (a,))}
        self.assertIn(("parcel_owner", "ROE CASEY A"), f); self.assertIn(("parcel_id", "X00 00001 0002"), f)
        self.assertEqual(con.execute("SELECT value FROM facts WHERE entity_id=? AND field='county_roll_check'", (b,)).fetchone()[0], "no match")
        self.assertEqual(employment.refresh_and_tag(con, self.case)["county_roll"]["checked"], 0)          # not repeated
        c = store.named(con, "Address", "200 Example Ct, Riverton 45406"); con.commit()
        self.assertEqual(employment.refresh_and_tag(con, self.case)["county_roll"]["checked"], 1)          # only the new one
        con.close()
