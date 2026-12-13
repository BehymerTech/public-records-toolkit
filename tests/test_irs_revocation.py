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
        p = self.tmp / "r2.txt"; p.write_text(FX.read_text().replace("09/01/2021", "10/02/2022"))
        out = runner.run(RV, self.case, {"eins": "111111111", "fixture": str(p)})
        self.assertTrue(out["ev_id"]); self.assertIn("reinstatement date: was 2021-09-01, now 2022-10-02", self.q("SELECT content_md FROM evidence WHERE ev_id=?", out["ev_id"])[0][0])

    def test_nothing_on_the_list_says_so_and_files_nothing(self):
        out = runner.run(RV, self.case, {"eins": "999999999", "fixture": str(FX)})
        self.assertTrue(out["unchanged"]); self.assertIn("None of them is on the auto-revocation list", out["summary"])

if __name__ == "__main__":
    unittest.main()
