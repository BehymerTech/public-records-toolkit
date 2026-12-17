import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import create, store

class Create(unittest.TestCase):
    def setUp(self):
        self.con = store.connect(":memory:"); self.addCleanup(self.con.close)

    def test_person_needs_first_and_last_and_is_not_added_twice(self):
        with self.assertRaises(ValueError): create.create(self.con, "Person", {"first": "Pat"})
        a = create.create(self.con, "Person", {"first": "Pat", "last": "Example", "state_id": "XX123", "birth_year": "1980"})
        self.assertTrue(a["created"])
        self.assertEqual(len(self.con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field IN ('state_id','birth_year')", (a["id"],)).fetchall()), 2)
        b = create.create(self.con, "Person", {"first": "pat", "last": "example"})
        self.assertEqual((b["created"], b["existing"][0]["id"]), (False, a["id"]))
        c = create.create(self.con, "Person", {"first": "Pat", "last": "Example"}, force=True)       # a different person with the same name
        self.assertTrue(c["created"])
        self.assertFalse(create.create(self.con, "Person", {"first": "Other", "last": "Name", "state_id": "XX123"})["created"])   # same state ID
        with self.assertRaises(ValueError): create.create(self.con, "Person", {"first": "A", "last": "B", "birth_year": "80"})

    def test_an_organizations_ein_is_its_official_id(self):
        biz = create.create(self.con, "Business", {"name": "Quennell Arts Fund", "ein": "990000001"})
        ids = [r[0] for r in self.con.execute("SELECT value FROM facts WHERE entity_id=? AND field='state_id'", (biz["id"],))]
        self.assertEqual(ids, ["99-0000001"])                                          # shown like an educator's state ID
        again = create.create(self.con, "Business", {"name": "Quennell Arts Fund, Inc.", "ein": "99-0000001"})
        self.assertEqual((again["created"], again["id"], again["reason"]), (False, biz["id"], "that EIN"))
        p = store.add_entity(self.con, "Person", "Orla Dunmorrow")
        store.add_fact(self.con, p, "ein", "990000002")                                   # a sole proprietor's EIN is not a person's ID
        self.assertIsNone(self.con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='state_id'", (p,)).fetchone())
        old = store.add_entity(self.con, "Business", "Twinley Booster Club")              # stored before EINs were copied
        self.con.execute("INSERT INTO facts(id,entity_id,field,value,source_evidence) VALUES ('zz1',?,'ein','990000003','EV-0001')", (old,))
        self.assertEqual(store.mirror_eins(self.con), 1)
        self.assertEqual(self.con.execute("SELECT value, source_evidence FROM facts WHERE entity_id=? AND field='state_id'", (old,)).fetchone(), ("99-0000003", "EV-0001"))
        self.assertEqual(store.mirror_eins(self.con), 0)

    def test_business_and_address_required_fields(self):
        with self.assertRaises(ValueError): create.create(self.con, "Business", {})
        with self.assertRaises(ValueError): create.create(self.con, "Business", {"name": "Acme LLC", "ein": "123"})
        biz = create.create(self.con, "Business", {"name": "Acme LLC", "entity_no": "1234567"})
        self.assertFalse(create.create(self.con, "Business", {"name": "ACME LLC"})["created"])
        for bad in ({"street": "1 Example St"}, {"street": "1 Example St", "city": "Riverton", "state": "Ohio", "zip": "45402"}, {"street": "1 Example St", "city": "Riverton", "state": "OH", "zip": "454"}):
            with self.assertRaises(ValueError): create.create(self.con, "Address", bad)
        a = create.create(self.con, "Address", {"street": "1 Example St", "city": "Riverton", "state": "oh", "zip": "45402"})
        self.assertEqual((a["created"], a["name"]), (True, "1 Example St, Riverton, OH 45402"))
        self.assertFalse(create.create(self.con, "Address", {"street": "1 Example Street", "city": "Riverton", "state": "OH", "zip": "45402"})["created"])

    def test_social_and_unknown_type(self):
        s = create.create(self.con, "Social", {"platform": "instagram", "handle": "@acme_shop"})
        self.assertTrue(s["created"])
        with self.assertRaises(ValueError): create.create(self.con, "Social", {"platform": "", "handle": ""})
        with self.assertRaises(ValueError): create.create(self.con, "Vehicle", {})


class Api(unittest.TestCase):
    def test_post_entities(self):
        import http.client, json, shutil, tempfile, threading
        from ui import server
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        (tmp / "datastore").mkdir(); store.connect(tmp / "datastore" / "case.db").close()
        srv = server.make_server(tmp, host="127.0.0.1", port=0); self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start(); self.addCleanup(srv.shutdown)
        def call(body):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=15)
            c.request("POST", "/api/entities", json.dumps(body), {"Host": f"127.0.0.1:{srv.server_address[1]}", "Content-Type": "application/json"})
            r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close(); return r.status, d
        s, d = call({"type": "Person", "fields": {"first": "Pat", "last": "Example"}})
        self.assertEqual((s, d["created"]), (200, True))
        s, d = call({"type": "Person", "fields": {"first": "Pat", "last": "Example"}})
        self.assertEqual((s, len(d["existing"])), (409, 1))
        self.assertEqual(call({"type": "Address", "fields": {"street": "1 Main St"}})[0], 400)

if __name__ == "__main__":
    unittest.main()
