import copy, http.client, json, shutil, sys, tempfile, threading, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runner import config, pipeline
from ui import server

CONN = config.discover(ROOT / "connectors")
GOOD = {"name": "my-flow", "title": "My flow", "match": ["*.pdf", "*.TXT"], "stages": [
    {"id": "text", "connector": "tool-pdf-ocr", "inputs": {"file": "{file}", "work_dir": "{work_dir}"}},
    {"id": "evidence", "connector": "tool-file-evidence", "inputs": {"file": "{file}", "work_dir": "{work_dir}", "provided_by": "{provided_by}"}}]}

def bad(**change):
    d = copy.deepcopy(GOOD)
    for k, v in change.items():
        d[k] = v
    return d

class Validate(unittest.TestCase):
    def test_a_good_definition_is_cleaned(self):
        c = pipeline.validate(GOOD, CONN)
        self.assertEqual((c["pipeline"], c["match"], [s["id"] for s in c["stages"]]), ("my-flow", ["*.pdf", "*.txt"], ["text", "evidence"]))

    def test_each_mistake_has_a_message(self):
        st = lambda **kw: [dict(GOOD["stages"][0], **kw), GOOD["stages"][1]]
        cases = [bad(name="Bad Name"), bad(match=[]), bad(match=["../*.pdf"]), bad(stages=[]),
                 bad(stages=[GOOD["stages"][0]]),                                                     # nothing records evidence
                 bad(stages=st(connector="no-such")), bad(stages=st(inputs={"nope": "x"})), bad(stages=st(inputs={"file": "{file}"})),   # missing work_dir
                 bad(stages=st(inputs={"file": "{bogus}", "work_dir": "{work_dir}"})), bad(stages=st(inputs={"file": "{ev_id}", "work_dir": "{work_dir}"})),
                 bad(stages=[GOOD["stages"][0], dict(GOOD["stages"][0])])]                            # duplicate stage id
        for c in cases:
            with self.assertRaises(pipeline.PipelineError, msg=str(c)[:80]):
                pipeline.validate(c, CONN)

class Api(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "datastore").mkdir()
        from datastore import store
        store.connect(self.tmp / "datastore" / "case.db").close()
        self.srv = server.make_server(self.tmp, host="127.0.0.1", port=0); self.addCleanup(self.srv.server_close)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None):
        port = self.srv.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json"})
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close(); return r.status, d

    def test_create_edit_delete(self):
        self.call("GET", "/api/dropbox")                                       # makes the default workflow
        s, d = self.call("GET", "/api/pipelines")
        self.assertEqual(s, 200); self.assertIn("pdf-dropbox", [p["name"] for p in d["pipelines"]]); self.assertIn("tool-file-evidence", [c["id"] for c in d["connectors"]])
        self.assertEqual(self.call("POST", "/api/pipelines", GOOD)[0], 200)
        self.assertEqual(self.call("POST", "/api/pipelines", GOOD)[0], 400)    # already exists
        edited = dict(GOOD, title="Renamed", match=["*.md"])
        self.assertEqual(self.call("PUT", "/api/pipelines/my-flow", edited)[0], 200)
        mine = [p for p in self.call("GET", "/api/pipelines")[1]["pipelines"] if p["name"] == "my-flow"][0]
        self.assertEqual((mine["title"], mine["match"]), ("Renamed", ["*.md"]))
        self.assertEqual(self.call("PUT", "/api/pipelines/my-flow", dict(edited, stages=[]))[0], 400)
        self.assertEqual(self.call("DELETE", "/api/pipelines/my-flow")[0], 200)
        self.assertEqual(self.call("DELETE", "/api/pipelines/my-flow")[0], 404)
        self.assertEqual(self.call("DELETE", "/api/pipelines/pdf-dropbox")[0], 400)     # the last one stays

if __name__ == "__main__":
    unittest.main()
