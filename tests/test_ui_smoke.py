"""Functional test of the web pages: a toolkit server on the sample case, each page opened in headless Chrome, no script errors and the expected parts present.
Skipped when Node or Chrome/Chromium is not installed."""
import json, shutil, socket, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import actions, ingest, store

CHROME = next((p for p in (shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")) if p), None)
NODE = shutil.which("node")

@unittest.skipUnless(CHROME and NODE, "needs node and Chrome or Chromium")
class Smoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", cls.case)
        ingest.build(cls.case, cls.case / "datastore" / "case.db")
        con = store.connect(cls.case / "datastore" / "case.db")
        actions.import_tracker(con, cls.case / "tracker.md", "tracker.md")
        cls.person = con.execute("SELECT id FROM entities WHERE type='Person' ORDER BY name LIMIT 1").fetchone()[0]
        cls.biz = store.named(con, "Business", "Example Club Inc")
        con.commit(); con.close()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); cls.port = s.getsockname()[1]; s.close()
        cls.proc = subprocess.Popen([sys.executable, "-m", "ui.server", "--case", str(cls.case), "--host", "127.0.0.1", "--port", str(cls.port), "--no-scheduler"],
                                    cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**__import__("os").environ, "PRT_OFFLINE": "1"})
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close(); break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(10); shutil.rmtree(cls.tmp, ignore_errors=True)

    def visit(self, pages):
        out = subprocess.run([NODE, str(ROOT / "tests" / "ui_smoke.mjs"), f"http://127.0.0.1:{self.port}", CHROME, str(self.tmp / "chrome"), json.dumps(pages)],
                             capture_output=True, text=True, timeout=240)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        return {r["hash"]: r for r in json.loads(out.stdout.strip().splitlines()[-1])}

    def test_every_page_loads_without_script_errors(self):
        pages = [["#dashboard", ["#nav a"]], ["#triage", ["table"]], ["#search", ["input"]], ["#workflows", ["nav.tabs"]], ["#workflows/connectors", ["nav.tabs"]],
                 ["#workflows/browser", ["nav.tabs"]], ["#evidence", ["table"]], ["#evidence/EV-0001", ["h2"]], ["#documents", ["h2"]], ["#documents/tables", ["h2"]],
                 ["#entities", ["table"]], [f"#entities/{self.person}", ["h2"]], [f"#entities/{self.biz}", ["h2"]], ["#findings", ["table"]], ["#timeline", ["h2"]],
                 ["#connections", ["h2"]], ["#boards", ["h2"]], ["#share", ["h2"]], ["#help", ["h2"]], ["#settings", ["nav.tabs"]], ["#settings/logs", ["nav.tabs"]],
                 ["#settings/users", ["nav.tabs"]], ["#entities/duplicates", ["h2"]]]
        got = self.visit(pages)
        for hash_, r in got.items():
            with self.subTest(page=hash_):
                self.assertEqual(r["errors"], []); self.assertEqual(r["missing"], []); self.assertTrue(r["heading"].strip(), "the page drew nothing")

    def test_a_broken_page_is_caught(self):                                   # the test itself works: a thrown error is reported
        r = self.visit([["#dashboard", ["#no-such-thing"], "setTimeout(() => { throw new Error('boom'); }, 0); return 1;"]])["#dashboard"]
        self.assertEqual(r["missing"], ["#no-such-thing"]); self.assertTrue(any("boom" in e for e in r["errors"]))

if __name__ == "__main__":
    unittest.main()
