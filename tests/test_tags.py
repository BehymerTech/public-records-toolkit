import http.client, json, shutil, sqlite3, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import query, store, tags
from ui import server

RULES = [
    {"id": "revoked", "label": "Revoked", "important": True, "color": "bad",
     "any": [{"fact": {"field": ["issue", "detail"], "matches": r"\brevo(ked|cation)\b", "not_matches": r"\b(no|not|may)\b[^.;]{0,25}\brevo"}}]},
    {"id": "teacher-no-case", "label": "Teacher without a case", "any": [{"fact": {"field": "role", "equals": "teacher"}}], "none": [{"fact": {"field": "court_case"}}]},
    {"id": "both", "label": "Both", "all": [{"tag": "revoked"}, {"type": "Person"}]},
]

def seed(con):
    a = store.add_entity(con, "Person", "Jane Doe"); b = store.add_entity(con, "Person", "Sam Roe"); c = store.named(con, "Business", "Acme LLC")
    store.add_fact(con, a, "issue", "License revoked in 2024", loaded_from="t1")
    store.add_fact(con, b, "issue", "Board may revoke the license", loaded_from="t1")            # a pending notice, not a revocation
    store.add_fact(con, a, "role", "teacher", loaded_from="t1"); store.add_fact(con, b, "role", "teacher", loaded_from="t1")
    store.add_fact(con, b, "court_case", "2023CV1", loaded_from="t1")
    store.add_fact(con, c, "role", "vendor", loaded_from="t1")
    con.commit()
    return a, b, c

class Rules(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.a, self.b, self.c = seed(self.con)

    def holders(self, tag):
        return {r[0] for r in self.con.execute("SELECT entity_id FROM entity_tags WHERE tag_id=? AND source!='suppressed'", (tag,))}

    def test_a_finding_tags_the_record_it_is_about_but_a_tip_never_does(self):
        import tempfile, shutil
        from datastore import store, tags
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True); con = store.connect(d / "c.db"); self.addCleanup(con.close)
        ids = {n: store.add_entity(con, "Person", n) for n in ("Ann Lee", "Bob Fox", "Cy Poe")}
        for n, st, cat, text in (("Ann Lee", "supported", "credential-gap", "No permit was issued"), ("Bob Fox", "tip", "credential-gap", "Someone says no permit"), ("Cy Poe", "cleared", "credential-gap", "Permit found"), ("Ann Lee", "cleared", "", "Another check")):
            con.execute("INSERT INTO findings(id,entity_id,status,category,issue,source_evidence,record_ref) VALUES (?,?,?,?,?,'EV-0001',?)", (store.new_id(), ids[n], st, cat, text, n + text))
        rules = [{"id": "gap", "label": "Gap", "any": [{"finding": {"category": "credential-gap", "matches": "permit"}}]},
                 {"id": "clear", "label": "Cleared", "any": [{"finding": {"status": "cleared"}}], "none": [{"finding": {"status": ["tip", "open", "supported", "disputed"]}}]}]
        self.assertEqual(tags.apply(con, rules)["problems"], [])
        got = {(n, t): b for n, t, b in con.execute("SELECT e.name, x.tag_id, x.basis FROM entity_tags x JOIN entities e ON e.id=x.entity_id")}
        self.assertEqual(set(got), {("Ann Lee", "gap"), ("Cy Poe", "clear")}); self.assertIn("F-0001", got[("Ann Lee", "gap")]); self.assertIn("EV-0001", got[("Ann Lee", "gap")])
        with self.assertRaises(tags.RuleError):
            tags.validate({"id": "x", "any": [{"finding": {"status": "watch"}}]})

    def test_rules_apply_and_negations_hold(self):
        out = tags.apply(self.con, RULES)
        self.assertEqual(out["problems"], [])
        self.assertEqual(self.holders("revoked"), {self.a})
        self.assertEqual(self.holders("teacher-no-case"), {self.a})
        self.assertEqual(self.holders("both"), {self.a})                                        # a tag clause sees tags computed earlier in the run

    def test_the_reason_quotes_what_matched_and_follows_the_facts(self):
        tags.apply(self.con, RULES)
        why = lambda e, t: self.con.execute("SELECT basis FROM entity_tags WHERE entity_id=? AND tag_id=?", (e, t)).fetchone()[0]
        self.assertEqual(why(self.a, "revoked"), "issue: “License revoked in 2024”")
        self.assertNotIn("\\", why(self.a, "revoked")); self.assertNotIn("rule:", why(self.a, "revoked"))
        self.assertEqual(why(self.a, "teacher-no-case"), "role is “teacher”")
        self.assertEqual(why(self.a, "both"), "is tagged Revoked; is a Person")
        self.con.execute("UPDATE facts SET value='License revoked in 2019, restored 2020' WHERE entity_id=? AND field='issue'", (self.a,))
        tags.apply(self.con)
        self.assertIn("restored 2020", why(self.a, "revoked"))

    def test_rerun_follows_the_data_but_never_overrides_people(self):
        tags.apply(self.con, RULES)
        tags.add_manual(self.con, self.c, "revoked", "seen elsewhere")
        tags.remove(self.con, self.a, "revoked")                                                 # a person says it does not apply
        self.con.execute("DELETE FROM facts WHERE entity_id=? AND field='role'", (self.a,))
        tags.apply(self.con, RULES)
        self.assertEqual(self.holders("revoked"), {self.c})                                      # manual kept, suppressed not re-added
        self.assertEqual(self.holders("teacher-no-case"), set())                                 # computed tag followed the data
        tags.apply(self.con, RULES)
        self.assertEqual(self.holders("revoked"), {self.c})

    def test_bad_rules_are_reported_not_fatal(self):
        out = tags.apply(self.con, [{"id": "Bad Id"}, {"id": "ok", "any": [{"fact": {"field": "role", "matches": "("}}]}, {"id": "x", "any": [{"nope": 1}]}, RULES[0], RULES[0]])
        self.assertEqual(len(out["problems"]), 4)
        self.assertEqual(self.holders("revoked"), {self.a})

    def test_removed_from_config_drops_computed_tags_keeps_manual(self):
        tags.apply(self.con, RULES)
        tags.add_manual(self.con, self.c, "teacher-no-case")
        tags.apply(self.con, [RULES[0]])
        self.assertIsNone(self.con.execute("SELECT 1 FROM tag_defs WHERE id='both'").fetchone())
        self.assertEqual(self.con.execute("SELECT source FROM tag_defs WHERE id='teacher-no-case'").fetchone()[0], "manual")
        self.assertEqual(self.holders("teacher-no-case"), {self.c})

class Queries(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.a, self.b, self.c = seed(self.con)
        store.add_fact(self.con, self.a, "salary", "52000", loaded_from="t1"); store.add_fact(self.con, self.b, "salary", "48000", loaded_from="t1")
        store.add_fact(self.con, self.a, "hired", "2024-03-01", loaded_from="t1")
        tags.apply(self.con, RULES); self.con.commit()

    def find(self, q):
        sql, args = query.compile(q)
        return {r[0] for r in self.con.execute(f"SELECT e.id FROM entities e {'WHERE ' + sql if sql else ''}", args)}

    def test_language(self):
        a, b, c = self.a, self.b, self.c
        self.assertEqual(self.find(""), {a, b, c})
        self.assertEqual(self.find("type:Person and tag:revoked"), {a})
        self.assertEqual(self.find("doe"), {a})
        self.assertEqual(self.find("role:teacher not tag:revoked"), {b})
        self.assertEqual(self.find("-tag:revoked and type:person"), {b})
        self.assertEqual(self.find("tag:(revoked or nothing)"), {a})
        self.assertEqual(self.find('name:"jane doe"'), {a})
        self.assertEqual(self.find('name:"jane"'), set())                                         # quoted means the whole value
        self.assertEqual(self.find("name:Acme*"), {c})
        self.assertEqual(self.find("salary >= 50000"), {a})
        self.assertEqual(self.find("salary < 50000 or type:business"), {b, c})
        self.assertEqual(self.find("hired > 2024-01-01"), {a})
        self.assertEqual(self.find("(role:vendor or role:teacher) and not court_case:*"), {a, c})
        self.assertEqual(self.find("has:court_case"), {b})
        self.assertEqual(self.find("has:tag"), {a})
        self.assertEqual(self.find("100%"), set())                                                # wildcard characters in the data are literal

    def test_errors_say_where(self):
        for bad in ("tag:", "type:thing", "a and", "(a or b", '"x', "name >= 3", "a )"):
            with self.assertRaises(query.QueryError, msg=bad):
                query.compile(bad)

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"; (cls.case / "datastore").mkdir(parents=True); (cls.case / "config").mkdir()
        (cls.case / "config" / "tags.yaml").write_text("tags:\n  - id: revoked\n    label: Revoked\n    important: true\n    color: bad\n    any:\n      - fact: {field: issue, matches: 'revok'}\n")
        con = store.connect(cls.case / "datastore" / "case.db")
        cls.a, cls.b, cls.c = seed(con)
        con.close()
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

    def test_flow(self):
        s, out = self.call("POST", "/api/tags/apply")
        self.assertEqual((s, out["tags"]["revoked"]["entities"]), (200, 2))
        t = self.call("GET", "/api/tags")[1]["tags"]
        self.assertEqual((t[0]["id"], t[0]["count"], t[0]["important"]), ("revoked", 2, True))
        self.assertEqual(self.call("POST", "/api/tags", {"id": "watch", "label": "Watch", "color": "warn"})[0], 200)
        self.assertEqual(self.call("POST", "/api/tags", {"id": "watch", "label": "again"})[0], 400)
        self.assertEqual(self.call("POST", f"/api/entities/{self.c}/tags", {"tag": "watch", "basis": "hunch"})[0], 200)
        self.assertEqual(self.call("POST", f"/api/entities/{self.c}/tags", {"tag": "nope"})[0], 400)
        rows = self.call("GET", "/api/entities?tags=watch")[1]["rows"]
        self.assertEqual([r["name"] for r in rows], ["Acme LLC"])
        self.assertEqual(self.call("GET", "/api/entities?tags=watch,revoked")[1]["total"], 0)               # all of them
        self.assertEqual(self.call("GET", "/api/entities?tags=watch,revoked&tag_mode=any")[1]["total"], 3)
        self.assertEqual(self.call("GET", "/api/entities?q=" + "type%3APerson%20and%20tag%3Arevoked")[1]["total"], 2)
        s, e = self.call("GET", "/api/entities?q=type%3A")
        self.assertEqual(s, 400); self.assertIn("query", e["error"])
        d = self.call("GET", f"/api/entities/{self.a}")[1]
        self.assertEqual([x["id"] for x in d["tags"]], ["revoked"])
        self.assertEqual(self.call("DELETE", f"/api/entities/{self.a}/tags/revoked")[0], 200)
        self.assertEqual(self.call("GET", f"/api/entities/{self.a}")[1]["tags"], [])
        self.call("POST", "/api/tags/apply")
        self.assertEqual(self.call("GET", f"/api/entities/{self.a}")[1]["tags"], [])                       # removal sticks across a rerun
        self.assertEqual(self.call("PUT", "/api/tags/revoked", {"label": "x", "color": "nope"})[0], 400)  # a bad colour is refused
        self.assertEqual(self.call("PUT", "/api/tags/revoked", {"label": "Revoked (renamed)", "description": "mine", "color": "info", "important": False})[0], 200)
        row = [t for t in self.call("GET", "/api/tags")[1]["tags"] if t["id"] == "revoked"][0]
        self.assertEqual((row["label"], row["color"], row["edited"], row["source"]), ("Revoked (renamed)", "info", 1, "config"))
        self.call("POST", "/api/tags/apply")                                                              # syncing the file does not undo the edit
        row = [t for t in self.call("GET", "/api/tags")[1]["tags"] if t["id"] == "revoked"][0]
        self.assertEqual(row["label"], "Revoked (renamed)")
        self.assertEqual(self.call("DELETE", "/api/tags/revoked")[0], 400)                                # the rule itself is removed in the file
        self.assertEqual(self.call("PUT", "/api/tags/revoked", {"reset": True})[0], 200)
        row = [t for t in self.call("GET", "/api/tags")[1]["tags"] if t["id"] == "revoked"][0]
        self.assertEqual((row["label"] != "Revoked (renamed)", row["edited"]), (True, 0))
        self.assertEqual(self.call("DELETE", "/api/tags/watch")[0], 200)
        self.assertEqual(self.call("GET", "/api/query/check?q=a%20and")[1]["ok"], False)
        self.assertIn("role", [f["name"] for f in self.call("GET", "/api/query/vocabulary")[1]["fields"]])

class SchedulerRefresh(unittest.TestCase):
    def test_tags_follow_an_edited_config_without_a_restart(self):
        from ui import scheduler
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        (tmp / "datastore").mkdir(); (tmp / "config").mkdir()
        con = store.connect(tmp / "datastore" / "case.db"); e = store.add_entity(con, "Person", "Ann Able"); store.add_fact(con, e, "role", "teacher"); con.commit(); con.close()
        rules = tmp / "config" / "tags.yaml"
        rules.write_text("tags:\n  - id: teacher\n    label: Teacher\n    any:\n      - fact: {field: role, equals: teacher}\n")
        seen, logs = {}, []
        scheduler.refresh_tags_if_changed(tmp, seen, logs.append)
        scheduler.refresh_tags_if_changed(tmp, seen, logs.append)                          # unchanged file: nothing to do
        self.assertEqual(len(logs), 1)
        count = lambda: sqlite3.connect(tmp / "datastore" / "case.db").execute("SELECT COUNT(*) FROM entity_tags").fetchone()[0]
        self.assertEqual(count(), 1)
        import os, time
        rules.write_text("tags: []\n"); os.utime(rules, (time.time() + 5, time.time() + 5))
        scheduler.refresh_tags_if_changed(tmp, seen, logs.append)
        self.assertEqual((len(logs), count()), (2, 0))                                      # a tag removed from the file loses its computed holders
