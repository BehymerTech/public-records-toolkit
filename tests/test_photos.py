import http.client, json, shutil, struct, sys, tempfile, threading, unittest, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import photos, store
from ui import server

def png(w=2, h=2, shade=0):
    raw = b"".join(b"\x00" + bytes([shade, 0, 0] * w) for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.con = store.connect(self.tmp / "case.db"); self.addCleanup(self.con.close)
        self.e = store.add_entity(self.con, "Person", "Jane Doe"); self.con.commit()

    def test_sniffing_and_limits(self):
        self.assertEqual(photos.sniff(png()), "image/png")
        self.assertEqual(photos.sniff(b"\xff\xd8\xff\xe0abc"), "image/jpeg")
        self.assertEqual(photos.sniff(b"RIFF\0\0\0\0WEBPVP8 "), "image/webp")
        for bad in (b"<svg onload=alert(1)>", b"%PDF-1.7", b"", b"GIF"):
            self.assertIsNone(photos.sniff(bad))
        with self.assertRaises(ValueError):
            photos.add(self.con, self.tmp, self.e, b"<svg xmlns='http://www.w3.org/2000/svg'/>")
        with self.assertRaises(ValueError):
            photos.add(self.con, self.tmp, self.e, png() + b"0" * photos.MAX_BYTES)
        with self.assertRaises(LookupError):
            photos.add(self.con, self.tmp, "nope", png())

    def test_store_dedupe_primary_and_remove(self):
        a, made = photos.add(self.con, self.tmp, self.e, png(shade=1), "first", "page one")
        a2, again = photos.add(self.con, self.tmp, self.e, png(shade=1))
        b, _ = photos.add(self.con, self.tmp, self.e, png(shade=9))
        self.assertEqual((a2, made, again), (a, True, False))
        listed = photos.of_entities(self.con, [self.e])[self.e]
        self.assertEqual([(p["primary"], p["caption"]) for p in listed], [(True, "first"), (False, "")])
        photos.set_primary(self.con, b)
        self.assertEqual(photos.of_entities(self.con, [self.e])[self.e][0]["id"], b)
        path = self.tmp / self.con.execute("SELECT path FROM entity_photos WHERE id=?", (b,)).fetchone()[0]
        self.assertTrue(path.is_file())
        photos.remove(self.con, self.tmp, b)
        self.assertFalse(path.exists())
        self.assertTrue(photos.of_entities(self.con, [self.e])[self.e][0]["primary"])             # the other became the main one

class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"; (cls.case / "datastore").mkdir(parents=True)
        con = store.connect(cls.case / "datastore" / "case.db")
        cls.e = store.add_entity(con, "Person", "Jane Doe"); con.commit(); con.close()
        cls.srv = server.make_server(cls.case, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def call(self, method, path, body=None, ctype="application/json", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        data = body if isinstance(body, bytes) else (json.dumps(body) if body is not None else None)
        c.request(method, path, data, {"Host": f"127.0.0.1:{self.port}", "Content-Type": ctype, **(headers or {})})
        r = c.getresponse(); raw = r.read(); hdr = dict(r.getheaders()); c.close()
        try:
            return r.status, json.loads(raw or b"{}"), hdr
        except ValueError:
            return r.status, raw, hdr

    def test_upload_view_caption_remove(self):
        s, d, _ = self.call("POST", f"/api/entities/{self.e}/photos?caption=Staff%20page", png(), "image/png", {"X-Filename": "jane%20doe.png"})
        self.assertEqual((s, d["created"]), (200, True))
        pid = d["id"]
        s, raw, h = self.call("GET", f"/api/photos/{pid}")
        self.assertEqual((s, h["Content-Type"], raw[:4]), (200, "image/png", b"\x89PNG"))
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        ent = self.call("GET", f"/api/entities/{self.e}")[1]
        self.assertEqual((ent["photos"][0]["caption"], ent["photos"][0]["source"], ent["photos"][0]["primary"]), ("Staff page", "jane doe.png", True))
        self.assertEqual(self.call("GET", "/api/entities")[1]["rows"][0]["photo"], pid)
        self.assertEqual(self.call("PUT", f"/api/photos/{pid}", {"caption": "Official photo"})[0], 200)
        self.assertEqual(self.call("GET", f"/api/entities/{self.e}/photos")[1][0]["caption"], "Official photo")
        self.assertEqual(self.call("DELETE", f"/api/photos/{pid}")[0], 200)
        self.assertEqual(self.call("GET", f"/api/photos/{pid}")[0], 404)

    def test_refusals(self):
        self.assertEqual(self.call("POST", f"/api/entities/{self.e}/photos", b"not an image", "image/png")[0], 400)           # bytes decide, not the header
        self.assertEqual(self.call("POST", f"/api/entities/{self.e}/photos", b"<svg/>", "image/svg+xml")[0], 415)
        self.assertEqual(self.call("POST", "/api/entities/00000000-0000-0000-0000-000000000000/photos", png(), "image/png")[0], 404)
        self.assertEqual(self.call("POST", f"/api/entities/{self.e}/photos", png(), "image/png", {"Origin": "http://evil.example"})[0], 403)
