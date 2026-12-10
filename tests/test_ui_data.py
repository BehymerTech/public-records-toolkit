import http.client, json, shutil, sqlite3, sys, tempfile, threading, time, unittest
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import actions, ingest, store
from runner import config
from ui import server

FIX_BD = str(ROOT / "connectors" / "us" / "boarddocs" / "fixtures" / "feed.json")

class Base(unittest.TestCase):
    connectors_dir = None
    host = "127.0.0.1"
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "examples" / "sample-case", cls.tmp / "case")
        cls.case = cls.tmp / "case"
        ingest.build(cls.case, cls.case / "datastore" / "case.db")
        con = store.connect(cls.case / "datastore" / "case.db")
        actions.import_tracker(con, cls.case / "tracker.md", "tracker.md")
        store.upsert_board_note(con, "t", "vote:1", "vote", "2025-03-12", "Repair / pump-station", "Motion to approve", "Regular", "4A",
                                "Passed", (3, 2, 0, 0), json.dumps({"Roe, Casey": "Yes", "Doe, Jordan": "No"}), "EV-0002", "", "T1")
        store.upsert_board_note(con, "t", "evt:1", "event", "2025-04-09", "Special Meeting", "50% quorum_test")
        con.commit(); con.close()
        cls.srv = server.make_server(cls.case, host=cls.host, port=0, connectors_dir=cls.connectors_dir)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)
    def call(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = {"Host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        data = json.dumps(body) if body is not None else None
        if data: h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse(); raw = r.read(); c.close()
        try: return r.status, json.loads(raw)
        except ValueError: return r.status, raw

class ActionsAPI(Base):
    def test_list_filters_and_counts(self):
        code, d = self.call("GET", "/api/actions")
        self.assertEqual((code, len(d["rows"]), d["counts"]), (200, 8, {"complete": 3, "new": 3, "pending": 2}))
        self.assertEqual(d["rows"][0]["status"], "new")            # new first
        self.assertEqual(len(self.call("GET", "/api/actions?status=complete")[1]["rows"]), 3)
        self.assertEqual({r["kind"] for r in self.call("GET", "/api/actions?kind=draft")[1]["rows"]}, {"draft"})
        self.assertEqual(len(self.call("GET", "/api/actions?q=clerk")[1]["rows"]), 1)
        self.assertEqual(len(self.call("GET", "/api/actions?q=%25")[1]["rows"]), 0)   # '%' is literal, not a wildcard

    def test_confirming_a_status_marks_it_manual(self):
        row = next(r for r in self.call("GET", "/api/actions")[1]["rows"] if r["ref"] == "3")
        self.assertEqual(row["status_basis"], "heuristic")
        self.assertEqual(self.call("PUT", f"/api/actions/{row['id']}/status", {"status": "complete"})[0], 200)
        row = next(r for r in self.call("GET", "/api/actions")[1]["rows"] if r["ref"] == "3")
        self.assertEqual((row["status"], row["status_basis"]), ("complete", "manual"))
        self.assertEqual(self.call("PUT", f"/api/actions/{row['id']}/status", {"status": "done"})[0], 400)
        self.assertEqual(self.call("PUT", "/api/actions/00000000-0000-0000-0000-000000000000/status", {"status": "new"})[0], 404)

class BoardNotesAPI(Base):
    def test_filters_paging_and_detail(self):
        code, d = self.call("GET", "/api/board-notes")
        self.assertEqual((code, d["total"], d["counts"]), (200, 2, {"event": 1, "vote": 1}))
        self.assertEqual(d["rows"][0]["meeting_date"], "2025-04-09")           # newest first
        self.assertEqual(self.call("GET", "/api/board-notes?kind=vote")[1]["total"], 1)
        self.assertEqual(self.call("GET", "/api/board-notes?from=2025-04-01")[1]["total"], 1)
        self.assertEqual(self.call("GET", "/api/board-notes?q=pump")[1]["total"], 1)
        self.assertEqual(self.call("GET", "/api/board-notes?q=50%25")[1]["total"], 1)      # literal percent
        self.assertEqual(self.call("GET", "/api/board-notes?q=quorum_t")[1]["total"], 1)    # literal underscore
        self.assertEqual(self.call("GET", "/api/board-notes?q=%25")[1]["total"], 1)
        self.assertEqual(len(self.call("GET", "/api/board-notes?limit=1&offset=1")[1]["rows"]), 1)
        vote = self.call("GET", "/api/board-notes?kind=vote")[1]["rows"][0]
        det = self.call("GET", f"/api/board-notes/{vote['id']}")[1]
        self.assertEqual(det["ballots"], {"Roe, Casey": "Yes", "Doe, Jordan": "No"})
        self.assertEqual(self.call("GET", "/api/board-notes/00000000-0000-0000-0000-000000000000")[0], 404)

class NoDatastore(unittest.TestCase):
    def test_empty_case_returns_empty_lists(self):
        tmp = Path(tempfile.mkdtemp())
        srv = server.make_server(tmp, host="127.0.0.1", port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("GET", "/api/actions", headers={"Host": f"127.0.0.1:{srv.server_address[1]}"})
            d = json.loads(c.getresponse().read()); c.close()
            self.assertEqual((d["datastore"], d["rows"]), (False, []))
        finally:
            srv.shutdown(); srv.server_close(); shutil.rmtree(tmp)

def make_restricted_connectors(parent):
    root = Path(parent) / "connectors"
    shutil.copytree(ROOT / "connectors" / "us" / "boarddocs", root / "us" / "boarddocs")
    y = root / "us" / "boarddocs" / "connector.yaml"
    spec = yaml.safe_load(y.read_text())
    spec["sensitivity"] = "restricted"; spec["terms_note"] = "Test restricted terms."
    y.write_text(yaml.safe_dump(spec))
    return root

class RunsAPI(Base):
    @classmethod
    def setUpClass(cls):
        cls._rtmp = Path(tempfile.mkdtemp())
        cls.connectors_dir = make_restricted_connectors(cls._rtmp)
        super().setUpClass()
        config.save(cls.case, config.discover(cls.connectors_dir), "bd", "us-boarddocs",
                    {"site": "https://example.org/boarddocs/Board.nsf", "committee": "T", "from": "2025-03-01", "to": "2025-04-30", "fixture": FIX_BD})
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass(); shutil.rmtree(cls._rtmp)
    def wait(self, run_id):
        for _ in range(100):
            code, j = self.call("GET", f"/api/runs/{run_id}")
            if j["status"] in ("done", "error"):
                return j
            time.sleep(0.1)
        self.fail("run did not finish")

    def test_restricted_run_needs_acceptance_then_runs(self):
        code, job = self.call("POST", "/api/runs", {"config": "bd"})
        self.assertEqual(code, 202)
        j = self.wait(job["id"])
        self.assertEqual(j["status"], "error")
        self.assertIn("restricted", j["error"])
        code, job = self.call("POST", "/api/runs", {"config": "bd", "accept_restricted": True})
        j = self.wait(job["id"])
        self.assertEqual((j["status"], j["result"]["board_notes"]), ("done", 2))
        self.assertTrue(j["result"]["ev_id"].startswith("EV-"))
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        n = con.execute("SELECT COUNT(*) FROM board_notes WHERE loaded_from='connector:us-boarddocs'").fetchone()[0]; con.close()
        self.assertEqual(n, 2)
        runs = self.call("GET", "/api/runs?config=bd")[1]
        self.assertEqual({r["status"] for r in runs}, {"error", "done"})
        self.assertTrue((self.case / "runs" / "runs.jsonl").exists())

    def test_unknown_config_and_bad_input(self):
        self.assertEqual(self.call("POST", "/api/runs", {"config": "nope"})[0], 404)
        self.assertEqual(self.call("POST", "/api/runs", {"config": "../x"})[0], 400)
        self.assertEqual(self.call("GET", "/api/runs/zzzzzzzzzzzz")[0], 404)

class AllInterfaces(unittest.TestCase):
    def test_host_rules(self):
        h = server.host_allowed
        names = {"localhost", "myhost"}
        for ok in ("192.168.1.20:8770", "10.0.0.5", "[fe80::1]:8770", "[::1]:8770", "localhost:8770", "MyHost:8770", "127.0.0.1:1"):
            self.assertTrue(h(ok, names), ok)
        for bad in ("evil.example:8770", "evil.example", "", "192.168.1.20.evil.example:8770", "localhost.evil.example"):
            self.assertFalse(h(bad, names), bad)
        self.assertTrue(h("dps-tools.lan:8770", names | {"dps-tools.lan"}))

    def test_listens_on_all_addresses_and_accepts_lan_ip_host(self):
        tmp = Path(tempfile.mkdtemp())
        srv = server.make_server(tmp, port=0)             # default host: every address
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertIn(srv.server_address[0], ("::", "0.0.0.0"))
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)   # reachable over IPv4 even on the dual-stack socket
            c.request("GET", "/api/connectors", headers={"Host": f"192.168.1.20:{port}"})
            self.assertEqual(c.getresponse().status, 200); c.close()
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", "/api/connectors", headers={"Host": f"attacker.example:{port}"})
            self.assertEqual(c.getresponse().status, 403); c.close()
        finally:
            srv.shutdown(); srv.server_close(); shutil.rmtree(tmp)

if __name__ == "__main__":
    unittest.main()
