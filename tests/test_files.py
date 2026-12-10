import http.client, io, json, shutil, sys, tempfile, threading, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import store
from ui import server

class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        c = cls.case = cls.tmp / "case"
        (c / "datastore").mkdir(parents=True); (c / "config").mkdir(); (c / "deliverables" / "sub").mkdir(parents=True); (c / "evidence" / "items").mkdir(parents=True)
        (c / "deliverables" / "a.txt").write_text("hello"); (c / "deliverables" / "sub" / "b.csv").write_text("x,y\n1,2\n"); (c / "deliverables" / "page.html").write_text("<script>1</script>")
        (c / "deliverables" / ".secret").write_text("no"); (c / "config" / "tags.yaml").write_text("tags: []"); (cls.tmp / "outside.txt").write_text("outside")
        (c / "deliverables" / "link").symlink_to(cls.tmp / "outside.txt")
        store.connect(c / "datastore" / "case.db").close()
        cls.srv = server.make_server(c, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = c.getresponse(); raw = r.read(); h = dict(r.getheaders()); c.close()
        try:
            return r.status, json.loads(raw), h
        except ValueError:
            return r.status, raw, h

    def test_roots_and_listing(self):
        s, d, _ = self.call("GET", "/api/files")
        self.assertEqual(sorted(e["name"] for e in d["entries"]), ["deliverables", "evidence"])         # config and datastore are never roots
        s, d, _ = self.call("GET", "/api/files?path=deliverables")
        names = [e["name"] for e in d["entries"]]
        self.assertEqual(names[0], "sub"); self.assertIn("a.txt", names); self.assertNotIn(".secret", names)
        self.assertEqual(self.call("GET", "/api/files?path=deliverables/sub")[1]["parent"], "deliverables")

    def test_nothing_outside_a_root(self):
        for p in ("config", "datastore", "../", "deliverables/../config", "/etc", "deliverables/.secret", "deliverables/link"):
            self.assertEqual(self.call("GET", "/api/files?path=" + p)[0], 404, p)
            self.assertEqual(self.call("GET", "/api/files/raw?path=" + p)[0], 404, p)
        self.assertEqual(self.call("POST", "/api/files/zip", {"paths": ["config/tags.yaml"]})[0], 400)

    def test_download_and_safe_types(self):
        s, raw, h = self.call("GET", "/api/files/raw?path=deliverables/a.txt")
        self.assertEqual((s, raw, h["Content-Disposition"].split(";")[0]), (200, b"hello", "inline"))
        s, raw, h = self.call("GET", "/api/files/raw?path=deliverables/page.html")
        self.assertEqual((h["Content-Type"], h["Content-Disposition"].split(";")[0]), ("application/octet-stream", "attachment"))   # never shown in the page
        self.assertEqual(self.call("GET", "/api/files/raw?path=deliverables/a.txt&download=1")[2]["Content-Disposition"].split(";")[0], "attachment")

    def test_zip_of_a_selection(self):
        s, raw, h = self.call("POST", "/api/files/zip", {"paths": ["deliverables/sub", "deliverables/a.txt", "deliverables"]})
        self.assertEqual((s, h["Content-Type"]), (200, "application/zip"))
        names = sorted(zipfile.ZipFile(io.BytesIO(raw)).namelist())
        self.assertIn("deliverables/sub/b.csv", names); self.assertIn("deliverables/a.txt", names)
        self.assertFalse(any(".secret" in n or n.endswith("link") for n in names))
        self.assertEqual(self.call("POST", "/api/files/zip", {"paths": []})[0], 400)
