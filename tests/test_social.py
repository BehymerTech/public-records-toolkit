import json, shutil, sqlite3, sys, tempfile, threading, unittest, http.client
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import social, store
from ui import server

class Parse(unittest.TestCase):
    def test_handles_and_addresses(self):
        self.assertEqual(social.parse("ig", "@Sample_User")[:2], ("Instagram", "Sample_User"))
        self.assertEqual(social.parse("", "https://www.instagram.com/sample_user/")[:2], ("Instagram", "sample_user"))
        self.assertEqual(social.parse("", "https://twitter.com/Some1")[:2], ("X", "Some1"))
        self.assertEqual(social.parse("", "https://www.tiktok.com/@dancer")[:2], ("TikTok", "dancer"))
        self.assertEqual(social.parse("", "https://linkedin.com/company/acme-co/")[:2], ("LinkedIn", "acme-co"))
        self.assertEqual(social.parse("", "@bob@example.org")[:2], ("Mastodon", "bob@example.org"))
        self.assertEqual(social.parse("Fancybook", "name")[:2], ("Fancybook", "name"))
        for bad in (("", "https://example.org/x"), ("ig", "bad handle!"), ("ig", ""), ("", "name")):
            with self.assertRaises(ValueError, msg=str(bad)):
                social.parse(*bad)

class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)

    def test_same_account_is_one_entity_different_platform_is_another(self):
        a, made = social.get_or_create(self.con, "x", "@Jane_Doe")
        b, again = social.get_or_create(self.con, "twitter", "https://x.com/jane_doe")
        c, other = social.get_or_create(self.con, "instagram", "jane_doe")
        self.assertEqual((a, made, again), (b, True, False))
        self.assertNotEqual(a, c)
        self.assertEqual(self.con.execute("SELECT name FROM entities WHERE id=?", (a,)).fetchone()[0], "@Jane_Doe (X)")
        self.assertEqual(self.con.execute("SELECT value FROM facts WHERE entity_id=? AND field='platform'", (a,)).fetchone()[0], "X")

    def test_owners_are_people_or_businesses_many_to_many(self):
        s, _ = social.get_or_create(self.con, "instagram", "acme_shop")
        biz = store.named(self.con, "Business", "Acme Shop LLC")
        p1, p2 = store.add_entity(self.con, "Person", "Jane Doe"), store.add_entity(self.con, "Person", "Sam Roe")
        addr = store.named(self.con, "Address", "1 Example St")
        social.add_owner(self.con, s, biz, "confirmed", "listed on the filing")
        social.add_owner(self.con, s, p1, "self_reported")
        social.add_owner(self.con, s, p1, "confirmed", "bio says so")                   # same owner again: updates, no duplicate
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM links WHERE a_entity_id=? AND kind='account of'", (s,)).fetchone()[0], 2)
        self.assertEqual(self.con.execute("SELECT status FROM links WHERE a_entity_id=? AND b_entity_id=?", (s, p1)).fetchone()[0], "confirmed")
        for bad_owner in (addr, s):
            with self.assertRaises(ValueError):
                social.add_owner(self.con, s, bad_owner)
        with self.assertRaises(ValueError):
            social.add_owner(self.con, p2, p1)                                           # a person is not an account
        with self.assertRaises(ValueError):
            social.add_owner(self.con, s, p2, "sure")
        social.remove_owner(self.con, s, biz)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM links WHERE a_entity_id=?", (s,)).fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=? AND field='account_of'", (s,)).fetchone()[0], 1)

class Migration(unittest.TestCase):
    def test_old_database_is_upgraded_keeping_every_row_and_reference(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        db = tmp / "case.db"
        con = store.connect(db)
        p = store.add_entity(con, "Person", "Jane Doe"); b = store.named(con, "Business", "Acme")
        store.add_fact(con, p, "employer", "Acme", related=b)
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,created) VALUES ('l1',?,?,'employer','confirmed','2026-01-01')", (p, b))
        con.commit()
        con.execute("PRAGMA writable_schema=1")                                          # make it look like a database from before Social existed
        con.execute("UPDATE sqlite_master SET sql=replace(sql, ',''Social'')', ')') WHERE name='entities'")
        con.commit(); con.close()
        raw = sqlite3.connect(db)
        with self.assertRaises(sqlite3.IntegrityError):
            raw.execute("INSERT INTO entities(id,type,name) VALUES ('x','Social','@a (X)')")
        raw.close()
        con = store.connect(db)                                                          # opening it upgrades it
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entities").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM facts").fetchone()[0], 1)
        self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM links").fetchone()[0], 1)
        sid, _ = social.get_or_create(con, "x", "jane")
        social.add_owner(con, sid, p)
        con.commit()
        self.assertIn("'Social'", con.execute("SELECT sql FROM sqlite_master WHERE name='entities'").fetchone()[0])
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        con.close()
        store.connect(db).close()                                                        # a second open changes nothing

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"; (cls.case / "datastore").mkdir(parents=True)
        con = store.connect(cls.case / "datastore" / "case.db")
        cls.person = store.add_entity(con, "Person", "Jane Doe"); cls.biz = store.named(con, "Business", "Acme Shop LLC"); cls.addr = store.named(con, "Address", "1 Example St")
        con.commit(); con.close()
        cls.srv = server.make_server(cls.case, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_create_attach_list_and_remove(self):
        s, d = self.call("POST", "/api/social", {"platform": "instagram", "handle": "@acme_shop", "owner_ids": [self.biz, self.person], "status": "self_reported", "basis": "linked from the shop's site"})
        self.assertEqual((s, d["name"], d["created"]), (200, "@acme_shop (Instagram)", True))
        sid = d["id"]
        detail = self.call("GET", f"/api/entities/{sid}")[1]
        self.assertEqual(detail["entity"]["type"], "Social")
        self.assertEqual(sorted(o["name"] for o in detail["owners"]), ["Acme Shop LLC", "Jane Doe"])
        self.assertEqual(self.call("GET", f"/api/entities/{self.biz}")[1]["accounts"][0]["name"], "@acme_shop (Instagram)")
        self.assertEqual(self.call("GET", "/api/entities?type=Social")[1]["total"], 1)
        self.assertFalse(self.call("POST", "/api/social", {"platform": "ig", "handle": "https://instagram.com/ACME_SHOP"})[1]["created"])
        self.assertEqual(self.call("DELETE", f"/api/social/{sid}/owners/{self.person}")[0], 200)
        self.assertEqual(len(self.call("GET", f"/api/entities/{sid}")[1]["owners"]), 1)

    def test_validation(self):
        self.assertEqual(self.call("POST", "/api/social", {"platform": "", "handle": ""})[0], 400)
        self.assertEqual(self.call("POST", "/api/social", {"platform": "x", "handle": "ok_name", "owner_ids": [self.addr]})[0], 400)         # an address cannot own one
        self.assertEqual(self.call("GET", "/api/entities?type=Social")[1]["total"] >= 0, True)
        self.assertEqual(self.call("POST", "/api/social/" + self.person + "/owners", {"owner_id": self.biz})[0], 400)                     # a person is not an account
        self.assertEqual(self.call("GET", "/api/social/platforms")[1]["platforms"][0], "Facebook")

