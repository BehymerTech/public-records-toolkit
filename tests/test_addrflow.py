import json, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import addrflow, employment, parcels, store

HEAD = 'TXYR,"PARCELID","PARCELLOCATION","OWNERNAME1","OWNERNAME2","MAILINGNAME1","PADDR1","PADDR2","PADDR3","CLS","LUC",ASMTTOTAL,"SALESDTE","PRICE","PARCEL LOCATION ZIP","CITY/TOWNSHIP"'
ROWS = ['2026,"X00 00001 0002","100 SAMPLE CT","ROE CASEY A","","ROE CASEY A","100 SAMPLE CT","","RIVERTON OH 45406","R","510",211530.00,"25-SEP-20","143000","45406","RIVERTON"',
        '2026,"X00 00002 0001","200 EXAMPLE CT","DOE JORDAN Q AND / PAT R","","DOE JORDAN","9 FAR ST","","TOLEDO OH 43604","R","510",100000.00,"","","45406","RIVERTON"',
        '2026,"X00 00003 0001","300 OTHER CT","NOBODY KNOWN","","NOBODY","300 OTHER CT","","RIVERTON OH 45406","R","510",100000.00,"","","45406","RIVERTON"']
YAML = "sources:\n  - id: sample-oh\n    county: Sample\n    state: OH\n    fips: '39999'\n    type: csv\n    file: lists/parcels.zip\n    encoding: cp1252\n"

class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; (self.case / "lists").mkdir(parents=True); (self.case / "config").mkdir(); (self.case / "datastore").mkdir()
        with zipfile.ZipFile(self.case / "lists" / "parcels.zip", "w") as z:
            z.writestr("p.csv", ("\n".join([HEAD] + ROWS) + "\n").encode("cp1252"))
        (self.case / "config" / "county-sources.yaml").write_text(YAML)
        parcels.build(self.case, spec=parcels.load_sources(self.case)[0])
        self.con = store.connect(self.case / "datastore" / "case.db"); self.addCleanup(self.con.close)

    def addr(self, name, county="Sample County"):
        a = store.named(self.con, "Address", name)
        if county:
            store.add_fact(self.con, a, "county", county)
        self.con.commit()
        return a

    def test_owner_lines_become_names_to_match(self):
        self.assertEqual(addrflow.owner_names("PEMBERLY DAVID A AND / CHERYL R"), ["David Pemberly", "Cheryl Pemberly"])
        self.assertEqual(addrflow.owner_names("ROE CASEY A"), ["Casey Roe"])
        self.assertEqual(addrflow.owner_names("ACME HOLDINGS LLC"), ["Acme Holdings Llc"])

    def test_a_new_address_with_no_connection_is_checked_quietly(self):
        self.addr("300 Other Ct, Riverton 45406")
        self.assertEqual(addrflow.auto(self.con, self.case), {"ran": 1, "proposed": 0, "waiting": 0})
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='address-workflow'").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE field LIKE 'parcel_%'").fetchone()[0], 0)       # nothing written to the case
        self.assertEqual(addrflow.auto(self.con, self.case)["ran"], 0)                                                     # not repeated
        self.assertEqual(self.con.execute("SELECT status FROM address_workflow").fetchone()[0], "no-connection")

    def test_an_owner_who_is_in_the_case_gets_one_task_of_proposals_and_nothing_is_added_until_accepted(self):
        p = store.person(self.con, "Casey Roe")[0]
        a = self.addr("100 Sample Ct, Riverton 45406")
        done = employment.refresh_and_tag(self.con, self.case)["address_workflow"]
        self.assertEqual((done["ran"], done["proposed"]), (1, 1))
        task = self.con.execute("SELECT id, ai_class, status, source_evidence FROM actions WHERE loaded_from='address-workflow'").fetchall()
        self.assertEqual(len(task), 1); self.assertEqual(task[0][1:3], ("human", "new")); self.assertTrue(task[0][3].startswith("EV-"))
        rows = self.con.execute("SELECT kind, summary, status FROM ai_enrichments WHERE action_id=?", (task[0][0],)).fetchall()
        self.assertTrue(all(r[2] == "proposed" for r in rows))
        self.assertIn(("link", "Link Casey Roe and 100 Sample Ct, Riverton 45406: owner of the property at", "proposed"), rows)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=? AND field='parcel_owner'", (a,)).fetchone()[0], 0)
        from datastore import enrich
        ok, why = enrich.apply(self.con, self.con.execute("SELECT id FROM ai_enrichments WHERE summary LIKE '%parcel_owner%'").fetchone()[0], "tester")
        self.assertTrue(ok, why)
        self.assertEqual(self.con.execute("SELECT value, source_evidence FROM facts WHERE entity_id=? AND field='parcel_owner'", (a,)).fetchone()[0], "ROE CASEY A")
        ok, why = enrich.apply(self.con, self.con.execute("SELECT id FROM ai_enrichments WHERE kind='link'").fetchone()[0], "tester")
        self.assertTrue(ok, why); self.assertEqual(p, self.con.execute("SELECT a_entity_id FROM links").fetchone()[0])

    def test_a_person_can_run_it_on_any_address_and_a_rerun_reuses_the_task(self):
        a = self.addr("300 Other Ct, Riverton 45406")
        r = addrflow.run(self.con, self.case, a, actor="tester", manual=True)
        self.assertGreater(r["proposed"], 0); first = r["action_id"]
        self.assertEqual(addrflow.run(self.con, self.case, a, manual=True)["action_id"], first)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='address-workflow'").fetchone()[0], 1)
        self.assertEqual(addrflow.state(self.con, a)["status"], "proposed")

    def test_it_stops_with_a_plain_reason_when_the_county_or_source_is_missing(self):
        a = self.addr("100 Sample Ct, Riverton 45406", county="")
        r = addrflow.run(self.con, self.case, a, geocode=lambda con, eid, name: None)
        self.assertEqual(r["status"], "no-county")
        b = self.addr("1 Main St, Riverton 45406", county="Other County")
        r = addrflow.run(self.con, self.case, b)
        self.assertEqual(r["status"], "no-source"); self.assertIn("county-sources.yaml", r["steps"][-1]["detail"])
        c = self.addr("PO Box 5, Riverton 45406")
        self.assertEqual(addrflow.run(self.con, self.case, c)["status"], "no-parcel")

    def test_the_county_is_geocoded_when_the_address_has_none(self):
        a = self.addr("100 Sample Ct, Riverton 45406", county="")
        r = addrflow.run(self.con, self.case, a, manual=True, geocode=lambda con, eid, name: store.add_fact(con, eid, "county", "Sample County"))
        self.assertEqual(r["county"], "Sample County"); self.assertEqual(r["status"], "proposed")

if __name__ == "__main__":
    unittest.main()
