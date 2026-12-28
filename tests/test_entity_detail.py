import http.client, json, shutil, sqlite3, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import boards, store
from ui import server

class Detail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"; (cls.case / "datastore").mkdir(parents=True)
        con = store.connect(cls.case / "datastore" / "case.db")
        cls.p = store.add_entity(con, "Person", "Ann Able"); cls.q = store.add_entity(con, "Person", "Bob Baker"); cls.b = store.named(con, "Business", "Acme LLC")
        store.add_fact(con, cls.p, "role", "member", evidence="EV-0001", loaded_from="t", record_ref="r1")
        store.add_fact(con, cls.p, "salary", "50000", evidence="EV-0002", loaded_from="t", record_ref="r1")
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,created) VALUES ('l1',?,?,'employer','confirmed','listed on the filing','2025-01-01')", (cls.p, cls.b))
        con.execute("INSERT INTO findings(id,entity_id,category,status,role,issue,detail,record_ref,loaded_from) VALUES ('f1',?,'note','open','member','Missing form','Not on file','f:1','t')", (cls.p,))
        con.execute("INSERT INTO findings(id,ref,issue,status,confidence,entity_id,record_ref,loaded_from) VALUES ('c1','C-0001','Ann Able chaired the board','tip','low',?,'c1','t')", (cls.p,))
        bid, _ = boards.create(con, "Example School Board", "Example City Schools")
        store.upsert_board_note(con, "src", "v1", "vote", "2025-01-14", "Item", "Motion", mover="Ann Able", seconder="Bob Baker", ballots_json=json.dumps({"Ann Able": "Yes", "Bob Baker": "No"}), board_id=bid)
        store.upsert_board_note(con, "src", "v2", "vote", "2025-02-11", "Item 2", "Motion 2", mover="Bob Baker", ballots_json=json.dumps({"Ann Able": "Yes", "Bob Baker": "Yes"}), board_id=bid)
        con.commit(); con.close()
        cls.srv = server.make_server(cls.case, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    def test_detail_has_everything_about_the_entity(self):
        s, d = self.get(f"/api/entities/{self.p}")
        self.assertEqual(s, 200)
        self.assertEqual([(c["kind"], c["other_name"], c["status"], c["direction"]) for c in d["connections"]], [("employer", "Acme LLC", "confirmed", "out")])
        self.assertIn("Missing form", [f["issue"] for f in d["findings"]])
        self.assertIn(("C-0001", "tip"), [(c["ref"], c["status"]) for c in d["findings"]])
        b = d["board_activity"][0]
        self.assertEqual((b["board"], b["roll_calls"], b["moved"], b["seconded"], b["first"], b["last"]), ("Example School Board", 2, 1, 0, "2025-01-14", "2025-02-11"))
        # the other side of the connection sees it as incoming
        o = self.get(f"/api/entities/{self.b}")[1]
        self.assertEqual([(c["direction"], c["other_name"]) for c in o["connections"]], [("in", "Ann Able")])
        self.assertEqual(self.get(f"/api/entities/{self.q}")[1]["board_activity"][0]["seconded"], 1)
        self.assertEqual(self.get(f"/api/entities/{self.b}")[1]["board_activity"], [])            # only people have board activity

    def test_names_with_sql_wildcards_do_not_match_others(self):
        s, d = self.get(f"/api/entities/{self.p}")
        con = sqlite3.connect(self.case / "datastore" / "case.db"); eid = "b" * 36
        con.execute("INSERT INTO entities(id,type,name) VALUES (?,?,?)", (eid, "Person", "A_n Able")); con.commit(); con.close()
        self.assertEqual(self.get(f"/api/entities/{eid}")[1]["board_activity"], [])
