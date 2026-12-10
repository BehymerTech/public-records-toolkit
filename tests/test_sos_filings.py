import json, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store
from runner import run as runner

SOS = ROOT / "connectors" / "tools" / "sos-filings"
FE = ROOT / "connectors" / "tools" / "file-evidence"
TEXT = """--- page 1 (OCR) ---
DOC ID ----> 201700000001
ORIGINAL APPOINTMENT OF STATUTORY AGENT
--- page 2 (OCR) ---
DATE DOCUMENT ID - DESCRIPTION FILING EXPED CERT COPY
10/10/2017 201700000001 DOMESTIC NONPROFIT CORP - ARTICLES 99.00 0.00 0.00 0.00
03/04/2019 201900000002 DOMESTIC NONPROFIT CORP - AMENDMENT 50.00 0.00 0.00 0.00
Receipt
1234567
"""

class SosFilings(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "work"; (self.work / "text").mkdir(parents=True)

    def run_step(self, text):
        (self.work / "text" / "a.txt").write_text(text)
        p = subprocess.run([sys.executable, "fetch.py"], cwd=SOS, input=json.dumps({"file": "x.pdf", "work_dir": str(self.work)}), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        f = self.work / "sos_filings.json"
        return json.loads(f.read_text()) if f.exists() else None

    def test_finds_dated_rows_and_the_entity_number(self):
        d = self.run_step(TEXT)
        self.assertEqual(d["entity_no"], "1234567")
        self.assertEqual([(r["date"], r["doc_id"], r["description"], r["page"]) for r in d["rows"]],
                         [("2017-10-10", "201700000001", "DOMESTIC NONPROFIT CORP - ARTICLES", 2), ("2019-03-04", "201900000002", "DOMESTIC NONPROFIT CORP - AMENDMENT", 2)])

    def test_two_possible_entity_numbers_attach_nothing_and_no_rows_writes_nothing(self):
        self.assertEqual(self.run_step(TEXT + "7654321\n")["entity_no"], "")
        (self.work / "sos_filings.json").unlink()
        self.assertIsNone(self.run_step("nothing here"))

    def test_filings_become_dated_facts_on_the_business_with_that_entity_number(self):
        case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case); ingest.build(case, case / "datastore" / "case.db")
        con = sqlite3.connect(case / "datastore" / "case.db")
        biz = store.add_entity(con, "Business", "Example Club Inc.")
        store.add_fact(con, biz, "entity_no", "1234567"); con.commit(); con.close()
        self.run_step(TEXT)
        (case / "dropbox" / "processing").mkdir(parents=True, exist_ok=True); pdf = case / "dropbox" / "processing" / "a.pdf"; pdf.write_bytes(b"%PDF-1.4\n%%EOF")
        out = runner.run(FE, case, {"file": str(pdf), "work_dir": str(self.work)})
        con = sqlite3.connect(case / "datastore" / "case.db")
        try:
            rows = con.execute("SELECT f.date, f.value, f.record_ref, e.name FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field='sos_filing' ORDER BY f.date").fetchall()
            self.assertEqual(rows, [("2017-10-10", "DOMESTIC NONPROFIT CORP - ARTICLES", "201700000001", "Example Club Inc."), ("2019-03-04", "DOMESTIC NONPROFIT CORP - AMENDMENT", "201900000002", "Example Club Inc.")])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM entities WHERE name LIKE 'Ohio entity%'").fetchone()[0], 0)
        finally:
            con.close()

if __name__ == "__main__":
    unittest.main()
