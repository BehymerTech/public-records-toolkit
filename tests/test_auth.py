import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import actions, aiqueue, ingest, store, users
from ui import server

class Login(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"; ingest.build(self.case, self.db)
        con = store.connect(self.db); actions.import_tracker(con, self.case / "tracker.md", "tracker.md")
        con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created) VALUES ('c1','action',(SELECT id FROM actions LIMIT 1),'old note','JB','2026-01-01')")
        con.commit(); con.close()
        self.srv = server.make_server(self.case, host="127.0.0.1", port=0); self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))
        self.cookie = ""

    def call(self, method, path, body=None, cookie=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.port}"}
        if cookie if cookie is not None else self.cookie: h["Cookie"] = cookie if cookie is not None else self.cookie
        data = None
        if body is not None: data = json.dumps(body); h["Content-Type"] = "application/json"
        c.request(method, path, data, h); r = c.getresponse(); raw = r.read(); hd = dict(r.getheaders()); c.close()
        return r.status, (json.loads(raw) if raw else {}), hd

    def sign_in(self, u, p):
        s, d, hd = self.call("POST", "/api/auth/login", {"username": u, "password": p}, cookie="")
        if s == 200: self.cookie = hd["Set-Cookie"].split(";")[0]
        return s

    def test_open_until_the_first_account_then_login_is_required(self):
        self.assertEqual(self.call("GET", "/api/actions")[0], 200)
        s, d, _ = self.call("GET", "/api/auth/me"); self.assertTrue(d["setup_needed"])
        self.assertEqual(self.call("POST", "/api/auth/setup", {"username": "joe", "password": "short"})[0], 400)
        s, d, hd = self.call("POST", "/api/auth/setup", {"username": "joe", "password": "a long enough pass", "display": "Joe"})
        self.assertEqual(s, 200); self.assertIn("HttpOnly", hd["Set-Cookie"]); cookie = hd["Set-Cookie"].split(";")[0]
        self.assertEqual(self.call("GET", "/api/actions", cookie="")[0], 401)                                 # no session: refused
        self.assertEqual(self.call("GET", "/api/actions", cookie=cookie)[0], 200)
        self.assertEqual(self.call("POST", "/api/auth/setup", {"username": "x1", "password": "another long pass"}, cookie="")[0], 403)   # setup only once
        con = store.connect(self.db)                                                                              # earlier comments now belong to the first account
        self.assertEqual(con.execute("SELECT author FROM comments WHERE id='c1'").fetchone()[0], "joe"); con.close()
        self.assertFalse(b"scrypt" in (self.case / "datastore" / "case.db").read_bytes())                        # hashes live in auth.db, not case.db
        self.assertTrue((self.case / "datastore" / "auth.db").exists())

    def test_bad_password_logout_viewer_and_attribution(self):
        users.create(self.case, "joe", "a long enough pass", role="admin"); users.create(self.case, "vera", "another long pass", role="viewer")
        self.assertEqual(self.sign_in("joe", "wrong password!"), 401)
        self.assertEqual(self.sign_in("joe", "a long enough pass"), 200)
        aid = self.call("GET", "/api/actions")[1]["rows"][0]["id"]
        self.call("POST", "/api/comments", {"target_type": "action", "target_id": aid, "body": "mine", "author": "someone-else"})
        con = store.connect(self.db); self.assertEqual(con.execute("SELECT author FROM comments WHERE body='mine'").fetchone()[0], "joe"); con.close()   # the session decides the author
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/assign", {"assignee": "me"})[0], 200)
        self.assertEqual(self.call("GET", "/api/actions?assignee=me")[1]["rows"][0]["assignee"], "joe")
        ev = self.call("GET", f"/api/actions/{aid}")[1]["events"]; self.assertEqual((ev[-1]["summary"], ev[-1]["actor"]), ("Assigned to joe", "joe"))
        joe = self.cookie
        self.assertEqual(self.sign_in("vera", "another long pass"), 200)
        self.assertEqual(self.call("GET", "/api/actions")[0], 200)
        self.assertEqual(self.call("PUT", f"/api/actions/{aid}/assign", {"assignee": "me"})[0], 403)           # a viewer cannot change anything
        self.assertIn(self.call("POST", "/api/tts/prepare", {"text": "Hello."})[0], (200, 503))                # but may have text read aloud (changes nothing)
        self.assertEqual(self.call("GET", "/api/users")[0], 403)
        self.assertEqual(self.call("GET", "/api/users", cookie=joe)[0], 200)
        self.call("POST", "/api/auth/logout", {}); self.assertEqual(self.call("GET", "/api/actions")[0], 401)

    def test_accept_with_comment_keeps_the_ai_result_in_the_comments_and_can_pass_it_back(self):
        users.create(self.case, "joe", "a long enough pass", role="admin"); self.sign_in("joe", "a long enough pass")
        con = store.connect(self.db); seeded = {r[0] for r in con.execute("SELECT target_id FROM comments")}; con.close()               # the setUp comment sits on one task: use another
        aid = next(r["id"] for r in self.call("GET", "/api/actions")[1]["rows"] if r["status"] != "complete" and r["id"] not in seeded)
        self.call("PUT", f"/api/actions/{aid}/ai-class", {"class": "ai"})
        con = store.connect(self.db); aiqueue.claim(con, 50); aiqueue.submit(con, aid, "Two people match."); con.commit(); con.close()
        s, d, _ = self.call("PUT", f"/api/actions/{aid}/review", {"accepted": True, "comment": "Check the second one too.", "then": "ai"})
        self.assertEqual(s, 200)
        cs = self.call("GET", f"/api/comments?type=action&id={aid}")[1]
        self.assertEqual([(c["author"], c["kind"]) for c in cs][-2:], [("ai", "ai"), ("joe", "human")]); self.assertEqual(cs[-2]["body"], "Two people match.")
        row = next(r for r in self.call("GET", "/api/actions")[1]["rows"] if r["id"] == aid)
        self.assertEqual((row["owner"], row["ai_state"], row["review_state"]), ("ai", "queued", ""))            # handed straight back
        # the AI is shown the person's comment but not its own earlier write-up as theirs
        con = store.connect(self.db); ctx = aiqueue.claim(con, 50); con.close()
        mine = next(c for c in ctx if c["id"] == aid)
        self.assertEqual([c["text"] for c in mine["investigator_comments"]], ["Check the second one too."])
        hist = [(e["summary"], e["actor"]) for e in self.call("GET", f"/api/actions/{aid}")[1]["events"]]
        self.assertIn(("Accepted the AI result with a comment", "joe"), hist); self.assertIn(("Passed to the AI pass for another look", "joe"), hist)

    def test_accept_and_close_completes_the_task(self):
        users.create(self.case, "joe", "a long enough pass", role="admin"); self.sign_in("joe", "a long enough pass")
        aid = next(r["id"] for r in self.call("GET", "/api/actions")[1]["rows"] if r["status"] != "complete")
        self.call("PUT", f"/api/actions/{aid}/ai-class", {"class": "ai"})
        con = store.connect(self.db); aiqueue.claim(con, 50); aiqueue.submit(con, aid, "Nothing further."); con.commit(); con.close()
        s, d, _ = self.call("PUT", f"/api/actions/{aid}/review", {"accepted": True, "comment": "Agreed.", "then": "close"})
        self.assertEqual(s, 200)
        row = next(r for r in self.call("GET", "/api/actions?status=complete")[1]["rows"] if r["id"] == aid)
        self.assertEqual((row["status"], row["review_state"]), ("complete", "accepted"))

    def test_bulk_and_saved_filters(self):
        users.create(self.case, "joe", "a long enough pass", role="admin"); self.sign_in("joe", "a long enough pass")
        ids = [r["id"] for r in self.call("GET", "/api/actions")[1]["rows"]][:3]
        s, d, _ = self.call("POST", "/api/actions/bulk", {"ids": ids, "op": "assign", "value": "me"}); self.assertEqual((s, d["done"]), (200, 3))
        s, d, _ = self.call("POST", "/api/actions/bulk", {"ids": ids, "op": "hand-off-ai"}); self.assertEqual(s, 200)
        s, d, _ = self.call("POST", "/api/actions/bulk", {"ids": ids, "op": "hand-off-ai"}); self.assertEqual(d["done"], 0)      # already with the AI: skipped, not an error
        self.assertEqual(self.call("POST", "/api/actions/bulk", {"ids": ids, "op": "nuke"})[0], 400)
        self.assertEqual(self.call("POST", "/api/actions/bulk", {"ids": [], "op": "assign"})[0], 400)
        self.assertEqual(self.call("PUT", f"/api/actions/{ids[0]}/priority", {"priority": "critical"})[0], 200)
        self.assertEqual(self.call("GET", "/api/actions?urgency=critical")[1]["rows"][0]["id"], ids[0])
        self.call("POST", "/api/triage/filters", {"name": "Mine, urgent", "params": {"assignee": "me", "urgency": "critical", "evil": "x"}})
        f = self.call("GET", "/api/triage/filters")[1]; self.assertEqual(f[0]["params"], {"assignee": "me", "urgency": "critical"})
        self.assertEqual(self.call("DELETE", f"/api/triage/filters/{f[0]['id']}")[0], 200)

class Reset(unittest.TestCase):
    def test_reset_tool_sets_a_new_password_and_ends_sessions(self):
        import subprocess
        tmp = Path(tempfile.mkdtemp()); (tmp / "datastore").mkdir()
        try:
            users.create(tmp, "joe", "the old password", role="admin"); tok = users.login(tmp, "joe", "the old password")
            users.update(tmp, "joe", password="x" * 12)           # same path the tool uses
            self.assertIsNone(users.from_token(tmp, tok)); self.assertIsNone(users.login(tmp, "joe", "the old password")); self.assertTrue(users.login(tmp, "joe", "x" * 12))
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "reset_password.py"), str(tmp)], capture_output=True, text=True)
            self.assertIn("joe", r.stdout)
            self.assertEqual(subprocess.run([sys.executable, str(ROOT / "tools" / "reset_password.py"), str(tmp), "nobody"], capture_output=True, text=True).returncode, 1)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
