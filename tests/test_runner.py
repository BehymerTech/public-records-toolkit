import json, shutil, sqlite3, sys, tempfile, textwrap, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
from datastore import ingest
from runner import run as runner

SAMPLE = ROOT / "examples" / "sample-case"
OH = ROOT / "connectors" / "oh" / "educator-core"
FIXTURE = str(OH / "fixtures" / "profile-ZZ0000011.json")

def make_connector(parent, sensitivity="normal", fetch_body=None, facts=None):
    d = Path(parent) / "conn"
    d.mkdir()
    facts = facts if facts is not None else [{"entity_type": "Person", "field": "role"}]
    (d / "connector.yaml").write_text(json.dumps({"id": "test-conn", "jurisdiction": "US-ZZ", "title": "t", "tier": "T3", "sensitivity": sensitivity,
        "fetch": "python3 fetch.py", "terms_note": "test", "emits": {"evidence": {"type": "document"}, "facts": facts}}))
    body = fetch_body or textwrap.dedent('''
        import json
        print(json.dumps({"evidence": {"title": "Test item", "originals": [{"filename": "a.txt", "text": "hello"}]},
                          "facts": [{"entity_type": "Person", "name": "Zed, Zoe", "field": "role", "value": "tester"}]}))''')
    (d / "fetch.py").write_text(body)
    return d

class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.case = self.tmp / "case"
        shutil.copytree(SAMPLE, self.case)
    def tearDown(self):
        shutil.rmtree(self.tmp)
    def q(self, sql, *p):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            return con.execute(sql, p).fetchall()
        finally:
            con.close()

    def test_ohio_connector_end_to_end(self):
        ingest.build(self.case, self.case / "datastore" / "case.db")
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        self.assertEqual(out["ev_id"], "EV-0004")
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
        eid = self.q("SELECT entity_id FROM facts WHERE field='state_id' AND value='ZZ0000011'")[0][0]
        count = lambda f: self.q("SELECT COUNT(*) FROM facts WHERE entity_id=? AND field=?", eid, f)[0][0]
        self.assertEqual((count("credential"), count("assignment"), count("public_discipline")), (1, 2, 1))
        self.assertEqual(self.q("SELECT value FROM facts WHERE entity_id=? AND field='license_gap'", eid), [("2025",)])
        self.assertEqual({r[0] for r in self.q("SELECT DISTINCT source_evidence FROM facts WHERE entity_id=? AND field!='state_id'", eid)}, {"EV-0004"})
        self.assertEqual({r[0] for r in self.q("SELECT tier FROM facts WHERE entity_id=? AND field='credential'", eid)}, {"T1"})

    def test_ssn_dropped_only_birth_year_kept_for_deconfliction(self):
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        raw = (Path(out["folder"]) / "originals" / "profile-ZZ0000011.json").read_text()
        self.assertNotIn("XXX-XX-0000", raw)
        self.assertIn("BirthDate", raw)
        self.assertEqual(self.q("SELECT value FROM facts WHERE field='birth_date'"), [])
        self.assertEqual(self.q("SELECT value FROM facts WHERE field='birth_year'"), [("1980",)])

    def test_rerun_adds_evidence_but_no_duplicate_people_or_facts(self):
        runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        before = [self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("entities", "facts")]
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        self.assertEqual(out["ev_id"], "EV-0005")
        self.assertEqual(before, [self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("entities", "facts")])

    def test_restricted_requires_opt_in(self):
        d = make_connector(self.tmp, sensitivity="restricted")
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})
        self.assertEqual(runner.run(d, self.case, {}, accept_restricted=True)["facts"], 1)

    def test_undeclared_fact_rejected(self):
        d = make_connector(self.tmp, facts=[{"entity_type": "Person", "field": "something_else"}])
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})
        self.assertFalse((self.case / "evidence" / "items" / "EV-0004-test-item").exists())

    def test_path_traversal_filename_rejected(self):
        body = 'import json\nprint(json.dumps({"evidence": {"title": "x", "originals": [{"filename": "../evil.txt", "text": "x"}]}}))'
        d = make_connector(self.tmp, fetch_body=body)
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})

    def test_connector_failure_writes_nothing(self):
        d = make_connector(self.tmp, fetch_body="import sys\nsys.exit(3)")
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})
        self.assertEqual(len(list((self.case / "evidence" / "items").glob("EV-*"))), 3)

class RunOnce(unittest.TestCase):
    def test_one_off_run_and_who_cannot(self):
        import tempfile, shutil
        from datastore import ingest
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case); ingest.build(case, case / "datastore" / "case.db")
        OH = ROOT / "connectors" / "oh" / "educator-core"
        out = runner.run_once(case, "oh-educator-core", {"state_id": "ZZ0000011", "fixture": str(OH / "fixtures")}, ROOT / "connectors")
        self.assertTrue(out["ev_id"]); self.assertFalse(list((case / "config" / "connectors").glob("*.yaml")) if (case / "config" / "connectors").exists() else [])
        with self.assertRaises(runner.ConnectorError): runner.run_once(case, "us-web-page-capture", {"page_url": "https://example.org"}, ROOT / "connectors")      # captured by hand
        with self.assertRaises(runner.ConnectorError): runner.run_once(case, "tool-backup", {}, ROOT / "connectors")                                                 # a processing step
        self.assertIn("COURTLISTENER", runner.once_blocked(case, __import__("runner.config", fromlist=["x"]).discover(ROOT / "connectors")["us-courtlistener"]))


if __name__ == "__main__":
    unittest.main()

class DiligentTests(unittest.TestCase):
    CONN = ROOT / "connectors" / "us" / "diligent-community"
    FIX = str(CONN / "fixtures" / "feed.json")
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.case = self.tmp / "case"
        shutil.copytree(SAMPLE, self.case)
        self.inputs = {"base_url": "https://example.org/diligent", "from": "2025-03-01", "to": "2025-04-30", "fixture": self.FIX}
    def tearDown(self):
        shutil.rmtree(self.tmp)
    def notes(self):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            return con.execute("SELECT meeting_date, title, body_md, source_evidence FROM board_notes WHERE loaded_from='connector:us-diligent-community' ORDER BY meeting_date").fetchall()
        finally:
            con.close()
    def test_one_note_per_meeting_with_minutes_flag(self):
        out = runner.run(self.CONN, self.case, self.inputs)
        self.assertEqual(out["board_notes"], 3)
        n = self.notes()
        self.assertEqual([x[0] for x in n], ["2025-03-12", "2025-04-09", "2025-04-16"])
        self.assertIn("Minutes posted: yes", n[0][2])
        self.assertIn("Minutes posted: no", n[1][2])
        self.assertIn("Documents posted: 0", n[1][2])
        self.assertIn("[Agenda]", n[0][2])
        self.assertEqual({x[3] for x in n}, {out["ev_id"]})
        self.assertEqual(ingest.verify_manifest(out["folder"]), [])
    def test_rerun_updates_in_place(self):
        runner.run(self.CONN, self.case, self.inputs)
        feed = json.load(open(self.FIX))
        feed["documents"]["103"]["Documents"].append({"Name": "Minutes April 16", "DocumentType": 2, "Format": "pdf"})
        alt = self.tmp / "feed2.json"
        alt.write_text(json.dumps(feed))
        runner.run(self.CONN, self.case, dict(self.inputs, fixture=str(alt)))
        n = self.notes()
        self.assertEqual(len(n), 3)
        self.assertIn("Minutes posted: yes", n[2][2])
    def test_undeclared_note_kind_rejected(self):
        d = make_connector(self.tmp, facts=[], fetch_body='import json\nprint(json.dumps({"evidence": {"title": "x", "originals": [{"filename": "a.txt", "text": "x"}]}, "board_notes": [{"kind": "vote", "meeting_date": "2025-01-01", "record_ref": "r"}]}))')
        with self.assertRaises(runner.ConnectorError):
            runner.run(d, self.case, {})

class BoardDocsTests(unittest.TestCase):
    CONN = ROOT / "connectors" / "us" / "boarddocs"
    def test_agendas_saved_as_text_and_notes_emitted(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            case = tmp / "case"
            shutil.copytree(SAMPLE, case)
            out = runner.run(self.CONN, case, {"site": "https://example.org/boarddocs/Board.nsf", "committee": "T", "from": "2025-03-01",
                                               "to": "2025-04-30", "fixture": str(self.CONN / "fixtures" / "feed.json")})
            self.assertEqual(out["board_notes"], 2)
            folder = Path(out["folder"])
            self.assertIn("pump-station", evhelp.read(folder, "text/agenda-20250312-AAA111.txt"))
            self.assertTrue((folder / "originals" / "agenda-20250312-AAA111.html").exists())
            self.assertEqual(ingest.verify_manifest(folder), [])
            con = sqlite3.connect(case / "datastore" / "case.db")
            try:
                rows = con.execute("SELECT meeting_date, record_ref FROM board_notes WHERE loaded_from='connector:us-boarddocs' ORDER BY 1").fetchall()
                self.assertEqual(rows, [("2025-03-12", "boarddocs:AAA111"), ("2025-04-16", "boarddocs:BBB222")])
                # agenda text is linked to the evidence item, searchable through the evidence tables
                self.assertEqual(con.execute("SELECT COUNT(*) FROM evidence_files WHERE ev_id=? AND role='text' AND text_md LIKE '%pump-station%'", (out["ev_id"],)).fetchone()[0], 1)
            finally:
                con.close()
        finally:
            shutil.rmtree(tmp)

class LayoutTests(unittest.TestCase):
    """A workspace that keeps evidence under investigation/evidence/items (the earlier layout) must keep working."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.case = self.tmp / "case"
        (self.case / "investigation" / "evidence").mkdir(parents=True)
        shutil.copytree(SAMPLE / "evidence" / "items", self.case / "investigation" / "evidence" / "items")
        for f in ("people.csv", "actions.csv"):
            shutil.copy(SAMPLE / f, self.case / f)
    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_runner_continues_numbering_in_the_existing_layout(self):
        ingest.build(self.case, self.case / "datastore" / "case.db")
        out = runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        self.assertEqual(out["ev_id"], "EV-0004")
        self.assertIn("investigation/evidence/items/EV-0004", out["folder"].replace("\\", "/"))
        self.assertFalse((self.case / "evidence").exists())            # no second evidence tree was created
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            self.assertEqual(con.execute("SELECT folder FROM evidence WHERE ev_id='EV-0004'").fetchone()[0].split("-")[0], "investigation/evidence/items/EV")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], 4)
        finally:
            con.close()

    def test_run_only_ingests_the_new_item(self):
        con_path = self.case / "datastore" / "case.db"
        ingest.build(self.case, con_path)
        con = sqlite3.connect(con_path)
        con.execute("UPDATE evidence SET title='SENTINEL' WHERE ev_id='EV-0001'"); con.commit(); con.close()
        runner.run(OH, self.case, {"state_id": "ZZ0000011", "fixture": FIXTURE})
        con = sqlite3.connect(con_path)
        try:
            self.assertEqual(con.execute("SELECT title FROM evidence WHERE ev_id='EV-0001'").fetchone()[0], "SENTINEL")   # untouched: not re-read
        finally:
            con.close()
