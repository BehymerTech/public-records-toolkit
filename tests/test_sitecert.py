import http.client, json, os, shutil, socket, ssl, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import sitecert, users
from ui import server

try:
    import cryptography   # noqa: F401
    CRYPTO = True
except ImportError:
    CRYPTO = False
NAMES = ["records.home.arpa", "records"]

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

class Names(unittest.TestCase):
    def test_names(self):
        self.assertEqual(sitecert.clean_names([" Records.Local. ", "records.local", "", "box"]), ["records.local", "box"])
        for bad in ("http://a", "a:8443", "a b", "10.0.0.5", "-a", "a..b", "*.lan"):
            with self.assertRaises(ValueError, msg=bad): sitecert.clean_names([bad])
        self.assertIn("one-part", sitecert.advice("box.family.local")); self.assertEqual(sitecert.advice("box.local"), "")

@unittest.skipUnless(CRYPTO, "needs cryptography")
class Site(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; self.case.mkdir()
        p = mock.patch.dict(os.environ, {"PRT_TLS_HOME": str(self.tmp / "tls")}); p.start(); self.addCleanup(p.stop)

    def test_own_certificate_is_only_for_local_names(self):
        for bad in (["example.org"], []):
            with self.assertRaises(ValueError): sitecert.check({"names": bad, "https": True})
        with self.assertRaises(ValueError): sitecert.check({"names": ["box"], "https": True, "port": 80})

    def test_kept_until_the_names_change_and_the_key_is_private(self):
        cert, key = sitecert.ensure_own(self.case, NAMES); a, ca = cert.read_bytes(), (self.tmp / "tls" / "ca.crt").read_bytes()
        sitecert.ensure_own(self.case, NAMES); self.assertEqual(cert.read_bytes(), a)
        self.assertEqual([(self.tmp / "tls" / f).stat().st_mode & 0o777 for f in ("ca.key", "site.key")], [0o600, 0o600])
        sitecert.ensure_own(self.case, ["other.local"]); self.assertNotEqual((self.tmp / "tls" / "ca.crt").read_bytes(), ca)
        self.assertNotEqual(cert.read_bytes(), a)

    def test_renewed_before_it_ends_by_the_same_authority(self):
        cert, _ = sitecert.ensure_own(self.case, NAMES); a, ca = cert.read_bytes(), (self.tmp / "tls" / "ca.crt").read_bytes()
        with mock.patch.object(sitecert, "RENEW_DAYS", 400): sitecert.ensure_own(self.case, NAMES)
        self.assertNotEqual(cert.read_bytes(), a); self.assertEqual((self.tmp / "tls" / "ca.crt").read_bytes(), ca)

    @unittest.skipUnless(shutil.which("openssl"), "needs openssl")
    def test_the_authority_cannot_vouch_for_any_other_site(self):
        from cryptography.hazmat.primitives import serialization
        sitecert.ensure_own(self.case, NAMES); t = self.tmp / "tls"
        run = lambda *a: subprocess.run(["openssl", *a], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(run("verify", "-x509_strict", "-CAfile", str(t / "ca.crt"), str(t / "site.crt")).returncode, 0)
        for san in ("DNS:bank.example.org", "IP:10.0.0.5"):
            run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "x.key", "-out", "x.csr", "-subj", "/O=x")
            (self.tmp / "x.ext").write_text(f"subjectAltName={san}\n")
            r = run("x509", "-req", "-in", "x.csr", "-CA", str(t / "ca.crt"), "-CAkey", str(t / "ca.key"), "-extfile", "x.ext", "-out", "x.crt"); self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("permitted subtree violation", run("verify", "-CAfile", str(t / "ca.crt"), "x.crt").stderr, san)

    def test_certificate_files(self):
        cert, key = sitecert.ensure_own(self.case, NAMES)
        s = {"names": ["records"], "https": True, "mode": "files", "cert": str(cert), "key": str(key)}
        self.assertEqual(sitecert.check(s)["mode"], "files")
        for bad in ({"names": ["elsewhere"]}, {"key": str(cert)}, {"cert": "/etc/hostname"}, {"cert": ""}):
            with self.assertRaises(ValueError, msg=bad): sitecert.check({**s, **bad})
        self.assertTrue(sitecert.covers(["*.example.org"], "a.example.org")); self.assertFalse(sitecert.covers(["*.example.org"], "a.b.example.org"))

    def serve(self):
        srv = server.make_server(self.case, host="127.0.0.1", port=0); self.plain = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.ctx.https._stop(), srv.shutdown(), srv.server_close())); return srv
    def ask(self, method, path, body=None, tls=None, host=None, cookie=""):
        port = tls or self.plain; host = host or "127.0.0.1"
        if tls:
            cx = ssl.create_default_context(cafile=str(self.tmp / "tls" / "ca.crt")); c = http.client.HTTPSConnection("127.0.0.1", port, timeout=15, context=cx)
            c.sock = cx.wrap_socket(socket.create_connection(("127.0.0.1", port), 15), server_hostname=host)
        else: c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        h = {"Host": f"{host}:{port}", **({"Cookie": cookie} if cookie else {}), **({"Content-Type": "application/json"} if body is not None else {})}
        c.request(method, path, json.dumps(body) if body is not None else None, h); r = c.getresponse(); raw = r.read(); hd = dict(r.getheaders()); c.close()
        return r.status, raw, hd

    def test_https_from_the_settings_page_without_a_restart(self):
        srv = self.serve(); port = free_port(); users.create(self.case, "ann", "a long enough pass", role="admin")
        login = {"username": "ann", "password": "a long enough pass"}
        plain = self.ask("POST", "/api/auth/login", login)[2]["Set-Cookie"].split(";")[0]
        self.assertEqual(self.ask("GET", "/", host="records")[0], 403)                                    # not a name of this site yet
        self.assertEqual(self.ask("PUT", "/api/site", {"names": NAMES, "https": True, "port": port})[0], 401)
        s, raw, _ = self.ask("PUT", "/api/site", {"names": NAMES, "https": True, "port": port}, cookie=plain); self.assertEqual(s, 200, raw)
        self.assertEqual(json.loads(raw)["names"][0]["url"], f"https://records.home.arpa:{port}/")
        for n in NAMES: self.assertEqual(self.ask("GET", "/", tls=port, host=n)[0], 200)
        with self.assertRaises(ssl.SSLCertVerificationError): self.ask("GET", "/", tls=port, host="elsewhere")
        c = self.ask("POST", "/api/auth/login", login, tls=port, host="records")[2]["Set-Cookie"]          # over HTTPS: a Secure cookie with its own name
        self.assertRegex(c, r"^__Host-prt_session=.*; Secure"); c = c.split(";")[0]
        self.assertEqual(self.ask("GET", "/api/site", tls=port, host="records", cookie=c)[0], 200)
        self.assertEqual(self.ask("GET", "/api/site", tls=port, host="records", cookie=plain)[0], 401)
        s, raw, hd = self.ask("GET", "/api/site/ca.crt"); self.assertEqual((s, hd["Content-Type"]), (200, "application/x-x509-ca-cert")); self.assertNotIn(b"PRIVATE", raw)
        self.assertEqual(self.ask("GET", "/manifest.webmanifest")[2]["Content-Type"], "application/manifest+json")
        self.assertEqual(self.ask("GET", "/", host="records")[0], 200)                                     # the plain address keeps working ...
        self.ask("PUT", "/api/site", {"names": NAMES, "https": True, "port": port, "redirect": True}, cookie=plain)
        s, _, hd = self.ask("GET", "/", host="records"); self.assertEqual((s, hd["Location"]), (302, f"https://records:{port}/"))      # ... until visits are sent on
        self.assertEqual(self.ask("GET", "/")[0], 200)                                                      # never by address: the way back in
        with socket.socket() as busy:                                                                       # a port in use: refused, and what worked stays
            busy.bind(("127.0.0.1", 0)); busy.listen(1); taken = busy.getsockname()[1]
            s, raw, _ = self.ask("PUT", "/api/site", {"names": NAMES, "https": True, "port": taken}, cookie=plain); self.assertEqual(s, 400); self.assertIn(b"Nothing was changed", raw)
        self.assertEqual(self.ask("GET", "/", tls=port, host="records")[0], 200)
        self.ask("PUT", "/api/site", {"names": NAMES, "https": False, "port": port}, cookie=plain)
        with self.assertRaises(OSError): socket.create_connection(("127.0.0.1", port), 2).close()

    def test_icons_for_phones(self):
        srv = self.serve(); port = free_port(); sitecert.save(self.case, {"names": NAMES, "https": True, "port": port}); self.assertEqual(srv.ctx.https.apply(), "")
        png = (server.STATIC / "icons" / "apple-touch-icon.png").read_bytes()
        for p in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/apple-touch-icon-180x180.png"): self.assertEqual(self.ask("GET", p)[1], png, p)
        s, raw, hd = self.ask("HEAD", "/apple-touch-icon.png", tls=port, host="records"); self.assertEqual((s, raw, hd["Content-Length"]), (200, b"", str(len(png))))
        self.assertEqual(self.ask("HEAD", "/api/site")[0], 405)
        plain = f"http://records:{self.plain}/apple-touch-icon.png"
        s, raw, hd = self.ask("GET", "/", tls=port, host="records"); self.assertIn(f'href="{plain}"'.encode(), raw); self.assertIn("img-src 'self' " + plain, hd["Content-Security-Policy"])
        self.assertNotIn(b'href="http:', self.ask("GET", "/")[1])
        with self.assertRaises(ssl.SSLError), socket.create_connection(("127.0.0.1", port)) as c:              # a device that does not trust it
            ssl.create_default_context().wrap_socket(c, server_hostname="records")
        log = self.case / "runs" / "https.log"
        for _ in range(50):
            if "connection failed" in log.read_text(): break
            time.sleep(0.1)
        self.assertRegex(log.read_text(), "HEAD /apple-touch-icon.png https"); self.assertRegex(log.read_text(), "connection failed: SSL.*unknown ca")

    def test_a_silent_client_does_not_hold_up_others(self):
        srv = self.serve(); port = free_port(); sitecert.save(self.case, {"names": NAMES, "https": True, "port": port}); self.assertEqual(srv.ctx.https.apply(), "")
        with socket.create_connection(("127.0.0.1", port)):
            self.assertEqual(self.ask("GET", "/", tls=port, host="records")[0], 200)

if __name__ == "__main__":
    unittest.main()
