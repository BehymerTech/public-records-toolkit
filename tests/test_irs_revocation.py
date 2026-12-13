import shutil, sqlite3, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import run as runner

RV = ROOT / "connectors" / "us" / "irs-auto-revocation"
FX = RV / "fixtures" / "revocation.txt"

class Revocation(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
    def tearDown(self):
        shutil.rmtree(self.tmp)
    def q(self, sql, *p):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try: return con.execute(sql, p).fetchall()
        finally: con.close()

    def test_a_revoked_organization_is_filed_once_with_its_dates_and_then_nothing_new(self):
        out = runner.run(RV, self.case, {"eins": "99-0001234", "fixture": str(FX)})
        self.assertTrue(out["ev_id"])
        facts = dict(self.q("SELECT field, value FROM facts WHERE field LIKE 'irs_re%' OR field='ein'"))
        self.assertEqual((facts["irs_revocation_date"], facts["irs_revocation_posted"], facts["ein"]), ("2023-05-15", "2023-06-12", "990001234"))
        self.assertIn("no reinstatement", self.q("SELECT content_md FROM evidence WHERE ev_id=?", out["ev_id"])[0][0])
        again = runner.run(RV, self.case, {"eins": "990001234", "fixture": str(FX)})
        self.assertTrue(again["unchanged"]); self.assertEqual(again["ev_id"], "")                  # already recorded: nothing for Triage

    def test_a_name_finds_it_ignoring_spaces_and_the_zip_form_is_read(self):
        z = self.tmp / "r.zip"
        with zipfile.ZipFile(z, "w") as f: f.writestr("data.txt", FX.read_text())
        out = runner.run(RV, self.case, {"terms": "quarter-club", "state": "oh", "fixture": str(z)})
        self.assertTrue(out["ev_id"])

    def test_a_later_reinstatement_is_reported_as_a_difference(self):
        runner.run(RV, self.case, {"eins": "111111111", "fixture": str(FX)})
        p = self.tmp / "r2.txt"; p.write_text(FX.read_text().replace("01-SEP-2021", "02-OCT-2022"))
        out = runner.run(RV, self.case, {"eins": "111111111", "fixture": str(p)})
        self.assertTrue(out["ev_id"]); self.assertIn("reinstatement date: was 2021-09-01, now 2022-10-02", self.q("SELECT content_md FROM evidence WHERE ev_id=?", out["ev_id"])[0][0])

    def test_nothing_on_the_list_says_so_and_files_nothing(self):
        out = runner.run(RV, self.case, {"eins": "999999999", "fixture": str(FX)})
        self.assertTrue(out["unchanged"]); self.assertIn("None of them is on the auto-revocation list", out["summary"])

class Cache(unittest.TestCase):
    def test_an_unchanged_list_is_not_downloaded_again_and_a_newer_one_replaces_the_copy(self):
        import importlib.util, json, urllib.error
        spec = importlib.util.spec_from_file_location("rev_fetch", RV / "fetch.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        real_sleep = m.time.sleep; m.time.sleep = lambda s: None; self.addCleanup(setattr, m.time, "sleep", real_sleep)      # (m.time is the real time module)
        cache = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, cache)
        sent = []
        class Resp:
            def __init__(s, body, etag): s.body, s.headers = body, {"ETag": etag, "Last-Modified": "Tue, 08 Dec 2026 10:24:22 GMT"}
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return s.body
        answers = [Resp(b"v1", '"a"'), "304", Resp(b"v2", '"b"')]
        def fake(req, timeout=0):
            sent.append((req.get_header("If-none-match"), req.get_header("If-modified-since")))
            a = answers.pop(0)
            if a == "304": raise urllib.error.HTTPError(req.full_url, 304, "Not Modified", {}, None)
            return a
        old = m.urllib.request.urlopen; m.urllib.request.urlopen = fake
        try:
            raw, _, note = m.download(cache); self.assertEqual((raw, "downloaded" in note), (b"v1", True))
            raw, _, note = m.download(cache); self.assertEqual(raw, b"v1"); self.assertIn("saved copy reused", note)          # 304: nothing downloaded
            self.assertEqual(sent[1][0], '"a"')                                                                                   # the validator was sent back
            raw, _, note = m.download(cache); self.assertEqual(raw, b"v2")
            self.assertEqual(json.loads((cache / "revocation.json").read_text())["etag"], '"b"')
        finally:
            m.urllib.request.urlopen = old

if __name__ == "__main__":
    unittest.main()
