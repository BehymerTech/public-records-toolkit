import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import edit, social, store
from ui import server

class Edit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.p = store.add_entity(self.con, "Person", "Jane Doe")
        self.b = store.named(self.con, "Business", "Acme LLC")
        store.add_fact(self.con, self.p, "role", "teechr", note="typo in the source", loaded_from="src.csv")
        self.con.commit()

    def fid(self, eid, field):
        return self.con.execute("SELECT id FROM facts WHERE entity_id=? AND field=?", (eid, field)).fetchone()[0]

    def test_rename_person_keeps_old_name_as_alias_and_logs(self):
        edit.edit_entity(self.con, self.p, name="Jane Q. Doe")
        row = self.con.execute("SELECT name, name_key FROM entities WHERE id=?", (self.p,)).fetchone()
        self.assertEqual(row[0], "Jane Q. Doe")
        self.assertTrue(store.persons_named(self.con, "Jane Doe"))                       # the old spelling still finds her
        h = edit.history(self.con, self.p)
        self.assertEqual((h[0]["action"], h[0]["detail"]["before"], h[0]["detail"]["after"]), ("rename", "Jane Doe", "Jane Q. Doe"))

    def test_rename_business_cannot_collide(self):
        other = store.named(self.con, "Business", "Beta Inc")
        with self.assertRaises(ValueError):
            edit.edit_entity(self.con, other, name="Acme LLC")
        edit.edit_entity(self.con, other, name="Beta Incorporated", description="  renamed ")
        self.assertEqual(self.con.execute("SELECT name, description FROM entities WHERE id=?", (other,)).fetchone(), ("Beta Incorporated", "renamed"))

    def test_retype_among_person_business_address_only(self):
        a = store.named(self.con, "Address", "Main St")
        edit.edit_entity(self.con, a, type_="Business")
        self.assertEqual(self.con.execute("SELECT type FROM entities WHERE id=?", (a,)).fetchone()[0], "Business")
        s, _ = social.get_or_create(self.con, "x", "jane")
        for bad in ((s, "Person"), (self.p, "Social"), (self.p, "Thing")):
            with self.assertRaises(ValueError):
                edit.edit_entity(self.con, bad[0], type_=bad[1])

    def test_edited_fact_stays_corrected_when_the_source_is_loaded_again(self):
        fid = self.fid(self.p, "role")
        edit.edit_fact(self.con, fid, value="teacher", note="corrected")
        store.add_fact(self.con, self.p, "role", "teechr", note="typo in the source", loaded_from="src.csv")         # the same source loaded again
        vals = [r[0] for r in self.con.execute("SELECT value FROM facts WHERE entity_id=? AND field='role'", (self.p,))]
        self.assertEqual(vals, ["teacher"])
        self.assertEqual(edit.history(self.con, self.p)[0]["detail"]["before"]["value"], "teechr")

    def test_deleted_fact_stays_deleted_and_manual_facts_can_be_added(self):
        edit.delete_fact(self.con, self.fid(self.p, "role"))
        store.add_fact(self.con, self.p, "role", "teechr", note="typo in the source", loaded_from="src.csv")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (self.p,)).fetchone()[0], 0)
        fid = edit.add_fact(self.con, self.p, "employer", "Acme LLC", date="2026-01-05")
        self.assertEqual(self.con.execute("SELECT loaded_from, match_basis FROM facts WHERE id=?", (fid,)).fetchone(), ("manual", "manual"))
        with self.assertRaises(ValueError):
            edit.add_fact(self.con, self.p, "employer", "Acme LLC", date="2026-01-05")                   # already there
        with self.assertRaises(ValueError):
            edit.add_fact(self.con, self.p, "", "x")

    def test_delete_entity_only_when_nothing_depends_on_it(self):
        edit.add_fact(self.con, self.p, "employer", "Acme", None)
        store.add_fact(self.con, self.p, "works_for", "Acme", related=self.b)
        self.con.commit()
        with self.assertRaises(ValueError):
            edit.delete_entity(self.con, self.b)                                                         # a fact elsewhere points at it
        lone = store.named(self.con, "Business", "Lonely Co")
        store.add_fact(self.con, lone, "note", "x")
        out = edit.delete_entity(self.con, lone)
        self.assertEqual(out, {"deleted": "Lonely Co", "facts": 1})
        self.assertIsNone(self.con.execute("SELECT 1 FROM entities WHERE id=?", (lone,)).fetchone())
        self.assertEqual(edit.history(self.con, lone)[0]["action"], "delete_entity")                    # recoverable from the log

    def test_force_delete_clears_what_is_about_it_and_detaches_the_rest(self):
        c, b, new = self.con, self.b, store.new_id
        store.add_fact(c, self.p, "works_for", "Acme", related=b)
        lid, fid, cid, aid, nar = new(), new(), new(), new(), new()
        c.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,note) VALUES (?,?,?,'employed by','auto:employment')", (lid, self.p, b))
        c.execute("INSERT INTO findings(id,entity_id,issue,record_ref) VALUES (?,?,'x','r1')", (fid, b))
        c.execute("INSERT INTO findings(id,ref,issue,entity_id,record_ref) VALUES (?,'C-1','y',?,'r2')", (cid, b))
        c.execute("INSERT INTO comments(id,target_type,target_id,body,created) VALUES (?,'finding',?,'said','2026-01-01')", (new(), fid))
        c.execute("INSERT INTO actions(id,ref,kind,title,status,to_entity_id) VALUES (?,'7','records_request','Ask','pending',?)", (aid, b))
        c.execute("INSERT INTO actions(id,ref,kind,title,status,subject_entity_id) VALUES (?,?,'follow_up','Narrative','new',?)", (nar, "NAR-" + b[:8], b))
        c.commit()
        with self.assertRaises(ValueError):
            edit.delete_entity(c, b)
        out = edit.delete_entity(c, b, force=True, actor="pat"); c.commit()
        self.assertEqual(out["removed"], {"connections": 1, "findings": 2, "comments": 1})
        self.assertEqual(out["detached"], {"actions": 2, "facts from other entities": 1})
        for t, i in (("entities", b), ("links", lid), ("findings", fid), ("findings", cid)):
            self.assertIsNone(c.execute(f"SELECT 1 FROM {t} WHERE id=?", (i,)).fetchone(), t)
        self.assertEqual(c.execute("SELECT status, to_entity_id FROM actions WHERE id=?", (aid,)).fetchone(), ("pending", None))       # the request itself is kept
        self.assertEqual(c.execute("SELECT status FROM actions WHERE id=?", (nar,)).fetchone()[0], "complete")
        self.assertEqual(c.execute("SELECT value, related_entity_id FROM facts WHERE entity_id=? AND field='works_for'", (self.p,)).fetchone(), ("Acme", None))
        d = edit.history(c, b)[0]["detail"]
        self.assertEqual((d["forced_by"], sorted(x["issue"] for x in d["removed"]["findings"]), d["removed"]["connections"][0]["id"]), ("pat", ["x", "y"], lid))
        self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_account_platform_and_handle_edits_keep_name_and_key_in_step(self):
        s, _ = social.get_or_create(self.con, "ig", "janedoe")
        other, _ = social.get_or_create(self.con, "x", "janedoe")
        edit.edit_account(self.con, s, platform="TikTok")
        self.assertEqual(self.con.execute("SELECT name, name_key FROM entities WHERE id=?", (s,)).fetchone(), ("@janedoe (TikTok)", "tiktok:janedoe"))
        self.assertEqual(self.con.execute("SELECT value FROM facts WHERE entity_id=? AND field='platform'", (s,)).fetchone()[0], "TikTok")
        with self.assertRaises(ValueError):
            edit.edit_account(self.con, s, platform="X")                                                 # would duplicate another account
        with self.assertRaises(ValueError):
            edit.edit_fact(self.con, self.fid(s, "handle"), value="other")                               # use Edit account instead
        with self.assertRaises(ValueError):
            edit.edit_account(self.con, self.p, handle="x")

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"; (cls.case / "datastore").mkdir(parents=True)
        con = store.connect(cls.case / "datastore" / "case.db")
        cls.p = store.add_entity(con, "Person", "Jane Doe"); store.add_fact(con, cls.p, "role", "teechr")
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

    def test_edit_round_trip_through_the_api(self):
        d = self.call("GET", f"/api/entities/{self.p}")[1]
        fact = d["facts"]["role"]["rows"][0]
        self.assertIn("id", fact)
        self.assertEqual(self.call("PUT", f"/api/facts/{fact['id']}", {"value": "teacher"})[0], 200)
        self.assertEqual(self.call("GET", f"/api/entities/{self.p}")[1]["facts"]["role"]["rows"][0]["value"], "teacher")
        s, made = self.call("POST", f"/api/entities/{self.p}/facts", {"field": "employer", "value": "Acme", "date": "2026-02-01"})
        self.assertEqual(s, 200)
        self.assertEqual(self.call("PUT", f"/api/entities/{self.p}", {"description": "Teacher at Acme"})[1]["changed"]["description"][1], "Teacher at Acme")
        self.assertEqual(self.call("DELETE", f"/api/facts/{made['id']}")[0], 200)
        actions = [e["action"] for e in self.call("GET", f"/api/entities/{self.p}/edits")[1]]
        self.assertEqual(actions, ["delete_fact", "describe", "add_fact", "edit_fact"])

    def test_delete_needs_force_while_something_points_at_it(self):
        con = store.connect(self.case / "datastore" / "case.db")
        x, y = store.add_entity(con, "Person", "Lot Page"), store.add_entity(con, "Person", "Ann Other"); store.add_fact(con, y, "knows", "Lot Page", related=x)
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind) VALUES (?,?,?,'associated')", (store.new_id(), y, x)); con.commit(); con.close()
        r = self.call("GET", f"/api/entities/{x}/references")[1]
        self.assertEqual(r["references"]["connections"], 1); self.assertIn("connections", r["force_removes"])
        self.assertEqual(self.call("DELETE", f"/api/entities/{x}")[0], 400)
        s, d = self.call("DELETE", f"/api/entities/{x}?force=1")
        self.assertEqual((s, d["removed"]), (200, {"connections": 1}))
        self.assertEqual(self.call("GET", f"/api/entities/{x}")[0], 404)

    def test_errors(self):
        zero = "00000000-0000-0000-0000-000000000000"
        self.assertEqual(self.call("PUT", f"/api/entities/{zero}", {"name": "x"})[0], 404)
        self.assertEqual(self.call("PUT", f"/api/entities/{self.p}", {"name": ""})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/entities/{self.p}", {"type": "Social"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/facts/{zero}", {"value": "x"})[0], 404)
        self.assertEqual(self.call("DELETE", f"/api/facts/{zero}")[0], 404)
        self.assertEqual(self.call("POST", f"/api/entities/{self.p}/facts", {"field": "", "value": "x"})[0], 400)
