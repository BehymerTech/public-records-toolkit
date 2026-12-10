import http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ui import server

class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.srv = server.make_server(cls.tmp, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def call(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body); h.setdefault("Content-Type", "application/json")
        c.request(method, path, data, h)
        r = c.getresponse(); raw = r.read(); c.close()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw

    def test_lists_connectors_with_inputs(self):
        code, data = self.call("GET", "/api/connectors")
        self.assertEqual(code, 200)
        ids = {c["id"] for c in data}
        self.assertTrue({"oh-educator-core", "us-boarddocs", "us-diligent-community"} <= ids)
        bd = next(c for c in data if c["id"] == "us-boarddocs")
        self.assertIn("site", [i["name"] for i in bd["inputs"]])
        self.assertNotIn("_dir", bd)

    def test_save_view_and_yaml_on_disk(self):
        body = {"connector": "us-boarddocs", "inputs": {"site": "https://example.org/b/Board.nsf", "committee": "C1", "from": "2025-01-01", "to": "2025-12-31"}}
        code, saved = self.call("PUT", "/api/configs/board-2025", body)
        self.assertEqual(code, 200, saved)
        on_disk = yaml.safe_load((self.tmp / "config" / "connectors" / "board-2025.yaml").read_text())
        self.assertEqual(on_disk, {**body, "schedule": "manual"})
        self.assertEqual(self.call("GET", "/api/configs/board-2025")[1]["inputs"]["committee"], "C1")
        self.assertIn("board-2025", [c["name"] for c in self.call("GET", "/api/configs")[1]])

    def test_schedule_saved_validated_and_reported(self):
        body = {"connector": "us-boarddocs", "schedule": "weekly", "inputs": {"site": "https://example.org/b/Board.nsf", "committee": "C1", "from": "{today-30d}", "to": "{today+90d}"}}
        self.assertEqual(self.call("PUT", "/api/configs/weekly-agenda", body)[0], 200)
        self.assertEqual(self.call("GET", "/api/configs/weekly-agenda")[1]["schedule"], "weekly")
        s = next(x for x in self.call("GET", "/api/schedule")[1] if x["name"] == "weekly-agenda")
        self.assertEqual((s["schedule"], s["due"]), ("weekly", True))             # never run: due now
        self.assertEqual(self.call("PUT", "/api/configs/x2", {**body, "schedule": "hourly"})[0], 400)
        self.assertEqual(self.call("PUT", "/api/configs/x3", {**body, "connector": "oh-educator-core", "schedule": "daily", "inputs": {"state_id": "ZZ1"}})[0], 400)   # too often for that source
        bd = next(c for c in self.call("GET", "/api/connectors")[1] if c["id"] == "us-boarddocs")
        self.assertEqual(bd["polling"], {"recommended": "weekly", "minimum": "daily"})

    def test_validation_errors(self):
        good = {"site": "https://example.org/b", "committee": "C", "from": "2025-01-01", "to": "2025-02-01"}
        cases = [({"connector": "nope", "inputs": good}, "board-x"),
                 ({"connector": "us-boarddocs", "inputs": {**good, "to": ""}}, "board-x"),
                 ({"connector": "us-boarddocs", "inputs": {**good, "from": "yesterday"}}, "board-x"),
                 ({"connector": "us-boarddocs", "inputs": {**good, "extra": "1"}}, "board-x"),
                 ({"connector": "us-boarddocs", "inputs": {**good, "limit": "ten"}}, "board-x"),
                 ({"connector": "us-boarddocs", "inputs": good}, "Bad%20Name"),
                 ({"connector": "us-boarddocs", "inputs": good}, "..%2F..%2Fevil")]
        for body, name in cases:
            code, out = self.call("PUT", f"/api/configs/{name}", body)
            self.assertEqual(code, 400, (body, name, out))
        self.assertFalse((self.tmp / "config" / "connectors" / "evil.yaml").exists())

    def test_missing_config_is_404(self):
        self.assertEqual(self.call("GET", "/api/configs/nothing-here")[0], 404)

    def test_rebinding_and_cross_origin_refused(self):
        self.assertEqual(self.call("GET", "/api/connectors", host="evil.example:80")[0], 403)
        body = {"connector": "us-boarddocs", "inputs": {}}
        self.assertEqual(self.call("PUT", "/api/configs/x1", body, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("PUT", "/api/configs/x1", body, {"Content-Type": "text/plain"})[0], 415)

    def test_static_pages_and_traversal(self):
        code, html = self.call("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"Public Records Toolkit", html)
        self.assertEqual(self.call("GET", "/pages.json")[0], 200)
        self.assertEqual(self.call("GET", "/../server.py")[0], 404)
        self.assertEqual(self.call("GET", "/%2e%2e/server.py")[0], 404)

    def test_saved_config_runs_through_the_runner(self):
        from runner import run as runner
        case = self.tmp / "runcase"
        shutil.copytree(ROOT / "examples" / "sample-case", case)
        fx = str(ROOT / "connectors" / "us" / "boarddocs" / "fixtures" / "feed.json")
        from runner import config
        config.save(case, config.discover(ROOT / "connectors"), "bd-test", "us-boarddocs",
                    {"site": "https://example.org/boarddocs/Board.nsf", "committee": "T", "from": "2025-03-01", "to": "2025-04-30", "fixture": fx})
        out = runner.run_config(case, "bd-test", ROOT / "connectors")
        self.assertEqual(out["board_notes"], 2)

if __name__ == "__main__":
    unittest.main()
