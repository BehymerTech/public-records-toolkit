import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import duplicates, ingest, store
from ui import server

class Groups(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"; ingest.build(self.case, self.db)
        con = store.connect(self.db)
        self.a = store.add_entity(con, "Person", "Breann Mickey"); self.b = store.add_entity(con, "Person", "Breanna Mickey"); self.c = store.add_entity(con, "Person", "Mickey Breann")
        store.add_fact(con, self.a, "state_id", "OH" + "1" * 7)
        duplicates.refresh(con); con.commit(); con.close()
        self.srv = server.make_server(self.case, host="127.0.0.1", port=0); self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.port}"}; data = None
        if body is not None: data = json.dumps(body); h["Content-Type"] = "application/json"
        c.request(method, path, data, h); r = c.getresponse(); raw = r.read(); c.close()
        return r.status, (json.loads(raw) if raw else {})

    def mine(self):
        return [g for g in self.call("GET", "/api/entities/duplicate-groups")[1]["groups"] if any("Mickey" in m["name"] for m in g["members"])]

    def test_partners_are_grouped_together_with_the_identified_record_first(self):
        g = self.mine(); self.assertEqual(len(g), 1)
        self.assertEqual({m["name"] for m in g[0]["members"]}, {"Breann Mickey", "Breanna Mickey", "Mickey Breann"})
        self.assertEqual(g[0]["members"][0]["name"], "Breann Mickey")                      # the one with an official ID leads
        self.assertTrue(len(g[0]["pairs"]) >= 2)

    def test_not_duplicates_settles_the_group_and_join_works(self):
        s, d = self.call("POST", "/api/entities/duplicates/dismiss", {"ids": [self.a, self.b, self.c]})
        self.assertEqual((s, d["cleared"]), (200, 3)); self.assertEqual(self.mine(), [])
        con = store.connect(self.db); duplicates.refresh(con); con.commit(); con.close()
        self.assertEqual(self.mine(), [])                                                    # the rule does not put the tag back
        self.assertEqual(self.call("POST", "/api/entities/duplicates/dismiss", {"ids": ["x"]})[0], 400)

if __name__ == "__main__":
    unittest.main()
