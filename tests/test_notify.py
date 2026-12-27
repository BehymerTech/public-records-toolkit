import http.client, json, os, shutil, sqlite3, sys, tempfile, threading, time, unittest, urllib.error
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import aiqueue, browsersvc, ingest, notify, store, users, webpush
from runner import pipeline
from ui import notifier, server

try:
    import cryptography   # noqa: F401
    CRYPTO = True
except ImportError:
    CRYPTO = False

class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"; ingest.build(self.case, self.db)
        p = mock.patch.object(browsersvc, "profiles", lambda case: self.logins); self.logins = []; p.start(); self.addCleanup(p.stop)

    def sql(self, q, *a):
        con = store.connect(self.db)
        try:
            r = con.execute(q, a).fetchall(); con.commit(); return r
        finally:
            con.close()

    def ai_task(self, ref="T-1", title="Check Jordan Doe", failed=False):
        con = store.connect(self.db)
        try:
            t = aiqueue.add_task(con, title, "read it", ref=ref)
            con.execute("UPDATE actions SET ai_state='working' WHERE id=?", (t,)); aiqueue.submit(con, t, "Done.", failed=failed); con.commit()
            return t
        finally:
            con.close()

    def evidence(self, ev="EV-0901", age=120):
        self.sql("INSERT INTO evidence(ev_id,slug,title,folder) VALUES (?,?,?,?)", ev, "memo", "Memo on Jordan Doe", "evidence/items/" + ev)
        self.sql("INSERT INTO evidence_events VALUES (?,?,?,'collected','')", ev, ev, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age)))

    def notices(self, user=""):
        con = notify.connect(self.case)
        try:
            return notify.listing(con, user)
        finally:
            con.close()

class Scan(Case):
    def test_first_scan_announces_nothing_then_only_what_is_new(self):
        self.ai_task("T-0"); self.evidence("EV-0900", age=5)
        self.assertEqual((notify.scan(self.case), self.notices()), (0, []))
        t = self.ai_task("T-1")
        self.assertEqual(notify.scan(self.case), 1); self.assertEqual(notify.scan(self.case), 0)
        n = self.notices()[0]
        self.assertEqual((n["kind"], n["title"], n["detail"], n["link"]), ("ai", "T-1 is back from the AI pass", "Check Jordan Doe", "#triage/" + t))

    def test_a_task_sent_back_and_returned_again_is_announced_again(self):
        notify.scan(self.case); t = self.ai_task(); notify.scan(self.case)
        self.sql("UPDATE actions SET ai_at='2030-01-01T00:00:00' WHERE id=?", t)
        self.assertEqual(notify.scan(self.case), 1)

    def test_evidence_waits_until_its_facts_are_in_and_counts_them(self):
        notify.scan(self.case); self.evidence(age=5)
        self.assertEqual(notify.scan(self.case), 0)                                        # just filed: still being matched
        who = self.sql("SELECT id FROM entities LIMIT 1")[0][0]
        for ev in ("EV-0901", "EV-0001; EV-0901", "EV-09012"):                              # the last is another item
            self.sql("INSERT INTO facts(id,entity_id,field,value,source_evidence) VALUES (?,?,'title',?,?)", ev, who, ev, ev)
        with pipeline.PIPE_LOCK:
            self.assertEqual(notify.scan(self.case, time.time() + 90), 0)                  # the dropbox is still working
        self.assertEqual(notify.scan(self.case, time.time() + 90), 1)
        self.assertEqual((self.notices()[0]["title"], self.notices()[0]["link"]), ("EV-0901 filed: 2 facts", "#evidence/EV-0901"))

    def test_problems(self):
        notify.scan(self.case)
        self.ai_task("T-9", failed=True); pipeline.event(self.case, pipeline="p", file="bad.pdf", stage="*", status="failed", message="unreadable")
        self.logins = [{"name": "examplesite", "saved": "2026-01-01 10:00", "works": False}]
        self.assertEqual(notify.scan(self.case), 3); self.assertEqual(notify.scan(self.case), 0)
        self.assertEqual({n["kind"] for n in self.notices()}, {"problem"})

    def test_a_signed_out_page_is_recognised(self):
        self.assertTrue(browsersvc.signed_out("Log In\nForgot Account?\nA post\nCreate new account"))
        self.assertFalse(browsersvc.signed_out("Friends\nA post about a forgotten password\nLike"))

class People(Case):
    def test_read_marks_and_choices_are_each_persons_own(self):
        notify.scan(self.case); self.ai_task(); self.ai_task("T-2", failed=True); notify.scan(self.case)
        con = notify.connect(self.case); self.addCleanup(con.close)
        top = notify.listing(con, "ann")[0]["id"]
        notify.mark_read(con, "ann", upto=top)
        self.assertEqual((notify.unread(con, "ann"), notify.unread(con, "bob")), (0, 2))
        notify.set_prefs(con, "bob", {"kinds": {"problem": "off", "ai": "nonsense"}, "group_minutes": 7, "quiet": {"on": True, "start": "25:00"}})
        p = notify.prefs(con, "bob")
        self.assertEqual((p["kinds"]["problem"], p["kinds"]["ai"], p["group_minutes"], p["quiet"]["start"]), ("off", "push", 15, "22:00"))
        self.assertEqual((notify.unread(con, "bob"), len(notify.listing(con, "bob"))), (1, 1))

    def test_quiet_hours_over_midnight(self):
        at = lambda hm: time.mktime(time.strptime("2026-01-05 " + hm, "%Y-%m-%d %H:%M"))
        p = notify.clean_prefs({"quiet": {"on": True, "start": "22:00", "end": "07:00"}})
        self.assertEqual([notify.in_quiet(p, at(t)) for t in ("21:59", "22:00", "03:00", "07:00")], [False, True, True, False])

@unittest.skipUnless(CRYPTO, "needs cryptography")
class Push(Case):
    def sub(self, n=1):
        pub = webpush.new_key()[1]
        return {"endpoint": f"https://web.push.apple.com/dev{n}", "keys": {"p256dh": pub, "auth": webpush.b64(b"a" * 16)}}

    def setUp(self):
        super().setUp(); notify.scan(self.case); self.sent = []
        self.con = notify.connect(self.case); self.addCleanup(self.con.close)
        self.answer = ("sent", "")
    def send(self, dev, msg, priv, pub):
        self.sent.append((dev["username"], msg)); return self.answer
    def go(self, now, **k):
        notify.scan(self.case, now); return notify.deliver(self.case, now, self.send, **k)

    def test_the_standards_own_example(self):                                               # RFC 8291, appendix A
        got = webpush.encrypt(b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg",
                              webpush.unb64("DGv6ra1nlYgDCS1FRnbzlw"), webpush.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
        self.assertEqual(webpush.b64(got), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

    def test_the_signature_verifies(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        priv, pub = webpush.new_key(); head = webpush.vapid("https://web.push.apple.com/x", priv, pub)
        a, b, sig = head.split("t=")[1].split(",")[0].split("."); raw = webpush.unb64(sig)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64(pub)).verify(
            encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{a}.{b}".encode(), ec.ECDSA(hashes.SHA256()))
        self.assertEqual(json.loads(webpush.unb64(b))["aud"], "https://web.push.apple.com")

    def test_only_known_push_services(self):
        for bad in ("http://web.push.apple.com/x", "https://localhost/x", "https://push.apple.com.example.org/x", "https://web.push.apple.com:8443/x", "https://a" + "@web.push.apple.com/x", "https://10.0.0.1/x", "https://web.push.apple.com:x/"):
            self.assertFalse(webpush.endpoint_ok(bad), bad)
            with self.assertRaises(ValueError): notify.add_device(self.con, "ann", {**self.sub(), "endpoint": bad})
        self.assertTrue(webpush.endpoint_ok("https://fcm.googleapis.com/fcm/send/abc"))

    def test_push_is_grouped_and_names_nothing(self):
        notify.add_device(self.con, "ann", self.sub()); now = time.time()
        t = self.ai_task(); self.assertEqual(self.go(now), 1)
        self.assertEqual((self.sent[0][1]["body"], self.sent[0][1]["link"], self.sent[0][1]["unread"]), ("1 triage item ready for review", "#triage/" + t, 1))
        self.ai_task("T-2"); self.ai_task("T-3"); self.evidence()
        self.assertEqual(self.go(now + 60), 0)                                              # inside the 15 minutes
        self.assertEqual(self.go(now + 901), 1)
        m = self.sent[1][1]; self.assertEqual((m["body"], m["link"]), ("2 triage items ready for review · 1 evidence item filed", "#notifications"))
        self.assertNotRegex(json.dumps([x["body"] + x["title"] for _, x in self.sent]), "Jordan|EV-|T-")
        self.assertEqual(self.go(now + 5000), 0)

    def test_nothing_from_before_the_device_nothing_read_nothing_site_only(self):
        self.ai_task("T-0"); now = time.time(); notify.scan(self.case, now); notify.add_device(self.con, "ann", self.sub())
        self.assertEqual(self.go(now), 0)
        self.ai_task("T-1"); notify.scan(self.case, now); notify.mark_read(self.con, "ann", upto=99); self.assertEqual(self.go(now), 0)
        notify.set_prefs(self.con, "ann", {"kinds": {"ai": "site"}}); self.ai_task("T-2"); self.assertEqual(self.go(now), 0)
        self.assertEqual((self.sent, notify.unread(self.con, "ann")), ([], 1))

    def test_quiet_hours_hold_and_failures_are_retried(self):
        notify.add_device(self.con, "ann", self.sub()); now = time.time()
        with mock.patch.object(notify, "in_quiet", lambda p, n: True):
            self.ai_task(); self.assertEqual(self.go(now), 0)
        self.answer = ("failed", "offline"); self.assertEqual(self.go(now), 0); self.assertEqual(notify.devices(self.con, "ann")[0]["last_error"], "offline")
        self.assertEqual((self.go(now + 60), len(self.sent)), (0, 1))
        self.answer = ("sent", ""); self.assertEqual(self.go(now + 901), 1)

    def test_a_gone_device_is_forgotten_and_a_disabled_account_gets_nothing(self):
        notify.add_device(self.con, "ann", self.sub()); self.ai_task()
        self.assertEqual(self.go(time.time(), active=lambda u: False), 0); self.assertEqual(self.sent, [])
        self.answer = ("gone", ""); self.go(time.time()); self.assertEqual(notify.devices(self.con, "ann"), [])

    def test_accounts_that_may_receive(self):
        self.assertTrue(notifier.active(self.case)(""))
        users.create(self.case, "ann", "a long enough pass", role="admin"); users.create(self.case, "bob", "a long enough pass"); users.update(self.case, "bob", disabled=True)
        ok = notifier.active(self.case); self.assertEqual([ok("ann"), ok("bob"), ok("")], [True, False, False])

    def test_the_same_browser_moves_to_the_account_now_using_it(self):
        s = self.sub(); notify.add_device(self.con, "ann", s); notify.add_device(self.con, "bob", s)
        self.assertEqual((notify.devices(self.con, "ann"), len(notify.devices(self.con, "bob"))), ([], 1))

    def test_send_reads_the_push_services_answer(self):
        priv, pub = webpush.new_key(); s = self.sub(); dev = {"endpoint": s["endpoint"], **s["keys"]}; seen = []
        class Ok:
            def close(self): pass
        self.assertEqual(webpush.send(dev, {"a": 1}, priv, pub, lambda r, timeout: seen.append(r) or Ok())[0], "sent")
        self.assertEqual((seen[0].get_method(), seen[0].get_header("Content-encoding")), ("POST", "aes128gcm"))
        for code, want in ((410, "gone"), (404, "gone"), (403, "failed")):
            def no(r, timeout, code=code): raise urllib.error.HTTPError(r.full_url, code, "x", {}, None)
            self.assertEqual(webpush.send(dev, {}, priv, pub, no)[0], want)

class Api(Case):
    def test_each_account_sees_its_own_and_a_viewer_may_use_it(self):
        users.create(self.case, "ann", "a long enough pass", role="admin"); users.create(self.case, "vera", "a long enough pass", role="viewer")
        srv = server.make_server(self.case, host="127.0.0.1", port=0); port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start(); self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        notify.scan(self.case); self.ai_task(); notify.scan(self.case)
        def call(user, method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=15); h = {"Cookie": "prt_session=" + tok[user]} if user else {}
            if body is not None: h["Content-Type"] = "application/json"
            c.request(method, path, json.dumps(body) if body is not None else None, h); r = c.getresponse(); d = json.loads(r.read()); c.close(); return r.status, d
        tok = {u: users.login(self.case, u, "a long enough pass") for u in ("ann", "vera")}
        self.assertEqual(call("", "GET", "/api/notifications")[0], 401)
        nid = call("vera", "GET", "/api/notifications")[1]["rows"][0]["id"]
        self.assertEqual(call("vera", "POST", "/api/notifications/read", {"ids": [nid]}), (200, {"unread": 0}))
        self.assertEqual(call("ann", "GET", "/api/notifications?count=1")[1], {"unread": 1})
        self.assertEqual(call("vera", "POST", "/api/notifications/settings", {"group_minutes": 60})[1]["prefs"]["group_minutes"], 60)
        self.assertEqual(call("ann", "GET", "/api/notifications/settings")[1]["prefs"]["group_minutes"], 15)
        self.assertEqual(call("ann", "POST", "/api/notifications/test", {})[0], 400)
        self.assertEqual(call("ann", "POST", "/api/notifications/devices", {"subscription": {"endpoint": "https://example.org/x"}})[0], 400)
        self.assertEqual(call("ann", "POST", "/api/notifications/devices", {"subscription": "x"})[0], 400)
        self.assertEqual(call("vera", "PUT", "/api/site", {})[0], 403)

if __name__ == "__main__":
    unittest.main()
