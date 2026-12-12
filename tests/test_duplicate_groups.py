import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import careers, duplicates, ingest, store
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

    def test_join_aligned_joins_a_group_whose_pay_lines_match_and_leaves_the_rest(self):
        con = store.connect(self.db)
        line = "TEMPORARY New Hire 3/20/17 001 Administration Substitute Clerical $8.68 Hourly NTE 80 [BoardDocs attachment (%s)]"
        store.add_fact(con, self.a, "pay_event", "$8.68", note=line % "HR.pdf", date="2017-03-20"); store.add_fact(con, self.b, "pay_event", "$8.68", note=line % "Agenda.pdf", date="2017-03-20")
        con.commit(); con.close()
        self.assertEqual(self.call("POST", "/api/entities/duplicates/join-aligned", {"dry_run": True})[1], {"groups": 0})      # the swapped third record has no matching line
        con = store.connect(self.db); store.add_fact(con, self.c, "pay_event", "$8.68", note=line % "Other.pdf", date="2017-03-20"); con.commit(); con.close()
        pay = self.mine()[0]["pay"]; self.assertEqual([r["date"] for r in pay], ["2017-03-20"] * 3); self.assertEqual({r["entity"] for r in pay}, {self.a, self.b, self.c})
        self.assertEqual(self.call("POST", "/api/entities/duplicates/join-aligned", {"dry_run": True})[1], {"groups": 1})
        self.assertEqual(self.call("POST", "/api/entities/duplicates/join-aligned", {})[1], {"groups": 1})
        self.assertEqual(self.mine(), [])
        con = store.connect(self.db); self.assertEqual(con.execute("SELECT how FROM merges ORDER BY rowid DESC LIMIT 1").fetchone()[0], "pay-history"); con.close()

    def test_not_duplicates_settles_the_group_and_join_works(self):
        s, d = self.call("POST", "/api/entities/duplicates/dismiss", {"ids": [self.a, self.b, self.c]})
        self.assertEqual((s, d["cleared"]), (200, 3)); self.assertEqual(self.mine(), [])
        con = store.connect(self.db); duplicates.refresh(con); con.commit(); con.close()
        self.assertEqual(self.mine(), [])                                                    # the rule does not put the tag back
        self.assertEqual(self.call("POST", "/api/entities/duplicates/dismiss", {"ids": ["x"]})[0], 400)

class Careers(unittest.TestCase):
    HIRE = "TEMPORARY New Hire 3/20/17 001 Administration Substitute Clerical $8.68 Hourly NTE 80 [BoardDocs attachment (%s)]"

    def ev(self, note):
        return [careers.parse(note, "", "")]

    def test_the_same_line_under_both_names_in_different_documents_lines_up(self):
        r = careers.align(self.ev(self.HIRE % "HR.pdf"), self.ev(self.HIRE % "Agenda.pdf"))
        self.assertEqual(r["verdict"], "lines up")

    def test_two_lines_on_one_date_in_one_document_suggest_two_people(self):
        self.assertEqual(careers.align(self.ev(self.HIRE % "HR.pdf"), self.ev((self.HIRE % "HR.pdf").replace("$8.68", "$9.10")))["verdict"], "separate")

    def test_continuing_at_the_same_place_is_consistent_and_unrelated_is_no_overlap(self):
        later = "TEMPORARY Change of Contract 9/5/17 001 Administration Substitute Clerical $9.10 Hourly [BoardDocs attachment (Sep.pdf)]"
        self.assertEqual(careers.align(self.ev(self.HIRE % "HR.pdf"), self.ev(later))["verdict"], "consistent")
        other = "TEACHER New Hire 8/9/2023 001 Ponitz Teacher $53,947.00 [BoardDocs attachment (X.pdf)]"
        self.assertEqual(careers.align(self.ev(self.HIRE % "HR.pdf"), self.ev(other))["verdict"], "no overlap")

if __name__ == "__main__":
    unittest.main()
