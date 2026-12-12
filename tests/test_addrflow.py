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
        c = self.addr("PO Box 5, Riverton 45406", county="")
        self.assertEqual(addrflow.run(self.con, self.case, c)["status"], "mailing-only")
        self.assertEqual(self.con.execute("SELECT value FROM facts WHERE entity_id=? AND field='address_use'", (c,)).fetchone()[0], "mailing address only (PO box)")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=? AND field='county'", (c,)).fetchone()[0], 0)      # never geocoded
        d = self.addr("Main Street, Riverton 45406")
        self.assertEqual(addrflow.run(self.con, self.case, d)["status"], "no-parcel")

    def test_the_county_is_geocoded_when_the_address_has_none(self):
        a = self.addr("100 Sample Ct, Riverton 45406", county="")
        r = addrflow.run(self.con, self.case, a, manual=True, geocode=lambda con, eid, name: store.add_fact(con, eid, "county", "Sample County"))
        self.assertEqual(r["county"], "Sample County"); self.assertEqual(r["status"], "proposed")


class More(Flow):
    def test_a_live_arcgis_layer_and_a_json_service_are_searched_without_an_index(self):
        def fetch(url, params=None, headers=None):
            if url.endswith("/0") and params == {"f": "json"}:
                return {"fields": [{"name": "SITEADDRESS"}, {"name": "OWNER"}, {"name": "PARCELID"}]}
            if url.endswith("/query"):
                self.assertIn("LIKE '100 SAMPLE%'", params["where"])
                return {"features": [{"attributes": {"SITEADDRESS": "100 SAMPLE COURT", "OWNER": "ROE CASEY A", "PARCELID": "Z1"}}, {"attributes": {"SITEADDRESS": "100 SAMPLE AVE", "OWNER": "X", "PARCELID": "Z2"}}]}
            return {"data": {"hits": [{"addr": "100 Sample Ct", "who": "Roe Casey", "pin": "J1", "sold": "2020-01-02", "price": "$12,000"}]}}
        arc = {"id": "a", "type": "arcgis", "layer_url": "https://gis.example.gov/x/MapServer/0"}
        got, meta = parcels.search(self.case, arc, "100 Sample Ct, Riverton 45406", fetch=fetch)
        self.assertEqual([(p["parcel_id"], p["owner"]) for p in got], [("Z1", "ROE CASEY A")])
        js = {"id": "j", "type": "json", "url": "https://x.example.gov/s?q={address}", "records_path": "data.hits", "fields": {"location": "addr", "owner1": "who", "parcel_id": "pin", "sale_date": "sold", "sale_price": "price"}}
        got, _ = parcels.search(self.case, js, "100 Sample Ct", fetch=fetch)
        self.assertEqual((got[0]["parcel_id"], got[0]["sale_price"], got[0]["sale_date"]), ("J1", 12000.0, "2020-01-02"))
        (self.case / "config" / "county-sources.yaml").write_text("sources:\n  - {id: live, county: Sample, state: OH, type: arcgis, layer_url: 'https://gis.example.gov/x/MapServer/0'}\n")
        store.person(self.con, "Casey Roe"); a = self.addr("100 Sample Ct, Riverton 45406")
        self.assertEqual(addrflow.run(self.con, self.case, a, fetch=fetch)["status"], "proposed")

    def test_freshness_flags_an_old_index_and_a_newer_file(self):
        import datetime as dt
        f = parcels.freshness(self.case)[0]
        self.assertFalse(f["stale"])
        self.assertTrue(parcels.freshness(self.case, dt.date.today() + dt.timedelta(days=120))[0]["stale"])
        with zipfile.ZipFile(self.case / "lists" / "parcels2.zip", "w") as z:
            z.writestr("p.csv", HEAD + "\n")
        (self.case / "config" / "county-sources.yaml").write_text(YAML.replace("lists/parcels.zip", "lists/parcels*.zip"))
        f = parcels.freshness(self.case)[0]
        self.assertTrue(f["newer_file"] and f["stale"])

    def test_a_rebuilt_list_that_shows_a_new_owner_proposes_the_change_but_an_unchanged_one_stays_quiet(self):
        store.person(self.con, "Casey Roe"); a = self.addr("100 Sample Ct, Riverton 45406")
        addrflow.run(self.con, self.case, a)
        self.assertEqual(addrflow.auto(self.con, self.case)["ran"], 0)
        new = [r.replace("ROE CASEY A", "NEW OWNER LLC") for r in ROWS]
        with zipfile.ZipFile(self.case / "lists" / "parcels.zip", "w") as z:
            z.writestr("p.csv", ("\n".join([HEAD] + new) + "\n").encode("cp1252"))
        self.con.execute("UPDATE address_workflow SET built='2000-01-01'")                     # as if the first run used an older build
        r = addrflow.auto(self.con, self.case); parcels.build(self.case, spec=parcels.load_sources(self.case)[0])
        self.con.execute("UPDATE address_workflow SET built='2000-01-01'"); r = addrflow.auto(self.con, self.case)
        self.assertEqual(r["ran"], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE summary LIKE '%county_owner_changed%'").fetchone()[0], 1)

    def test_the_case_can_turn_automatic_runs_off_and_a_source_added_later_retries_no_source_addresses(self):
        self.addr("300 Other Ct, Riverton 45406")
        addrflow.set_automatic(self.case, False)
        self.assertEqual(addrflow.auto(self.con, self.case), {"off": True}); self.assertEqual(self.con.execute("SELECT COUNT(*) FROM address_workflow").fetchone()[0], 0)
        addrflow.set_automatic(self.case, True)
        saved = (self.case / "config" / "county-sources.yaml").read_text()
        (self.case / "config" / "county-sources.yaml").write_text("sources:\n  - {id: other, county: Elsewhere, state: OH, type: csv, file: lists/x.csv}\n")
        addrflow.auto(self.con, self.case); self.assertEqual(self.con.execute("SELECT status FROM address_workflow").fetchone()[0], "no-source")
        (self.case / "config" / "county-sources.yaml").write_text(saved)
        self.assertEqual(addrflow.auto(self.con, self.case)["ran"], 1)
        self.assertEqual(self.con.execute("SELECT status FROM address_workflow").fetchone()[0], "no-connection")

    def test_the_county_can_be_set_by_hand(self):
        a = self.addr("100 Sample Ct, Riverton 45406", county="")
        self.assertEqual(addrflow.set_county(self.con, a, "Sample", "tester"), "Sample County")
        self.assertEqual(addrflow.run(self.con, self.case, a, manual=True)["county"], "Sample County")
        with self.assertRaises(ValueError):
            addrflow.set_county(self.con, a, "")

    def test_other_lists_by_address_propose_a_link_only_for_a_name_already_in_the_case(self):
        from datastore import addrtables
        (self.case / "lists" / "orgs.csv").write_text("NAME,STREET,ZIP,EIN\nAcme Club Inc,100 Sample Ct,45406,11-111\nStranger Co,100 Sample Ct,45406,22-222\n")
        (self.case / "config" / "address-lookups.yaml").write_text("lookups:\n  - id: orgs\n    label: Registered organizations\n    file: lists/orgs.csv\n    encoding: utf-8\n    columns: {street: STREET, zip: ZIP, name: NAME}\n    show: [EIN]\n    link_kind: registered at\n")
        addrtables.build(self.case, addrtables.load(self.case)[0])
        b = store.named(self.con, "Business", "Acme Club LLC"); a = self.addr("100 Sample Ct, Riverton 45406")
        r = addrflow.run(self.con, self.case, a)
        self.assertEqual(r["status"], "proposed")
        links = self.con.execute("SELECT summary FROM ai_enrichments WHERE kind='link' AND summary LIKE '%registered at%'").fetchall()
        self.assertEqual(len(links), 1); self.assertIn("Acme Club LLC", links[0][0])
        self.assertIn("Stranger Co", self.con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role='text'", (r["ev_id"],)).fetchone()[0])

    def test_a_voter_style_list_names_only_the_people_already_in_the_case(self):
        from datastore import addrtables
        (self.case / "lists" / "v.csv").write_text("LAST,FIRST,ADDR,ZIP,STATUS\nROE,CASEY,100 SAMPLE CT,45406,ACTIVE\nSTRANGER,PAT,100 SAMPLE CT,45406,ACTIVE\n")
        (self.case / "config" / "address-lookups.yaml").write_text("lookups:\n  - id: v\n    label: Registered voter\n    file: lists/v.csv\n    encoding: utf-8\n    list_all: false\n    county: Elsewhere\n    columns: {street: ADDR, zip: ZIP, name: [FIRST, LAST]}\n    show: [STATUS]\n    link_kind: registered to vote at\n")
        addrtables.build(self.case, addrtables.load(self.case)[0])
        store.person(self.con, "Casey Roe"); a = self.addr("100 Sample Ct, Riverton 45406")
        addrflow.run(self.con, self.case, a)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE summary LIKE '%registered to vote at%'").fetchone()[0], 0)      # a list for another county is not searched
        (self.case / "config" / "address-lookups.yaml").write_text((self.case / "config" / "address-lookups.yaml").read_text().replace("Elsewhere", "Sample"))
        r = addrflow.run(self.con, self.case, a)
        text = self.con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role='text'", (r["ev_id"],)).fetchone()[0]
        self.assertIn("Casey Roe", text.title()); self.assertNotIn("STRANGER", text.upper())
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE kind='link' AND summary LIKE '%registered to vote at%'").fetchone()[0], 1)

    def test_the_same_finding_is_put_forward_once_across_reruns_tasks_and_directions(self):
        from datastore import enrich
        store.person(self.con, "Casey Roe"); a = self.addr("100 Sample Ct, Riverton 45406"); b = self.addr("200 Example Ct, Riverton 45406")
        r1 = addrflow.run(self.con, self.case, a, manual=True)
        r2 = addrflow.run(self.con, self.case, a, manual=True)                       # the same answer again: no second evidence item, no second copy of anything
        self.assertEqual(r1["ev_id"], r2["ev_id"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM evidence WHERE title LIKE 'County parcel lookup%'").fetchone()[0], 1)
        n = self.con.execute("SELECT COUNT(*) FROM ai_enrichments").fetchone()[0]
        link = {"a": a, "b": b, "kind": "same owner mailing address as"}
        i = store.new_id()
        self.con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (i, r1["action_id"], "link", json.dumps(link), "x", "high", r1["ev_id"], "q" * 20, "proposed", "2026-01-01"))
        self.assertEqual(enrich.twin(self.con, "link", {"a": b, "b": a, "kind": "Same owner mailing address as"}), i)      # the other end of the same link, in any order and case
        self.assertIsNone(enrich.twin(self.con, "link", {"a": b, "b": a, "kind": "owner of the property at"}))
        enrich.also_found(self.con, i, "EV-9999", "ADDR-9"); enrich.also_found(self.con, i, "EV-9999", "ADDR-9")
        self.assertEqual(self.con.execute("SELECT reason FROM ai_enrichments WHERE id=?", (i,)).fetchone()[0].count("also found in EV-9999"), 1)

    def test_owned_parcels_are_found_for_a_name_and_the_library_adds_a_source(self):
        self.assertEqual([p["parcel_id"] for p in parcels.owned_by(self.case, "Casey Roe")], ["X00 00001 0002"])
        from datastore import county_library
        county_library.add(self.case, "arcgis-template", county="Lucas", state="OH", fips="39095")
        self.assertIn("lucas-oh", [s["id"] for s in parcels.load_sources(self.case)])
        with self.assertRaises(ValueError):
            county_library.add(self.case, "arcgis-template", county="Lucas", state="OH")

if __name__ == "__main__":
    unittest.main()

if __name__ == "__main__":
    unittest.main()
