import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import store
from ui import server

class CaseHelp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        c = cls.case = cls.tmp / "case"; (c / "datastore").mkdir(parents=True); (c / "docs" / "help").mkdir(parents=True)
        (c / "docs" / "help" / "methods.md").write_text("# Our methods\n\nWe use public records.\n")
        (c / "docs" / "help" / "index.json").write_text(json.dumps([
            {"id": "case-methods", "title": "Our methods", "path": "docs/help/methods.md"},
            {"id": "readme", "title": "Shadow", "path": "docs/help/methods.md"},                      # cannot shadow a toolkit page
            {"id": "case-escape", "title": "Escape", "path": "../outside.md"},
            {"id": "case-bad", "title": "Not markdown", "path": "docs/help/index.json"}]))
        (cls.tmp / "outside.md").write_text("secret")
        con = store.connect(c / "datastore" / "case.db"); store.add_entity(con, "Person", "Ann Able"); con.commit(); con.close()
        cls.srv = server.make_server(c, host="127.0.0.1", port=0)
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

    def test_case_pages_are_listed_and_served_from_the_case(self):
        s, pages = self.get("/api/help")
        mine = {p["id"]: p for p in pages if p.get("case")}
        self.assertEqual(sorted(mine), ["case-escape", "case-methods"])                                  # a page that is not .md is not listed at all
        self.assertEqual((mine["case-methods"]["group"], mine["case-methods"]["available"]), ("This case", True))
        self.assertFalse(mine["case-escape"]["available"])                                              # a path that leaves the case folder is never read
        self.assertEqual([p["title"] for p in pages if p["id"] == "readme"], ["Overview (the README)"])
        s, d = self.get("/api/help/case-methods")
        self.assertIn("Our methods", d["markdown"])
        self.assertEqual(self.get("/api/help/case-escape")[0], 404)
        self.assertEqual(self.get("/api/help/sources-and-methods")[0], 200)

    def test_live_source_counts(self):
        s, d = self.get("/api/sources/stats")
        self.assertEqual((s, d["datastore"], d["entities"]), (200, True, 1))
