import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store, tags
from runner import run as runner

OH = ROOT / "connectors" / "oh" / "educator-core"

class Tagged(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.fx = self.tmp / "fx"; shutil.copytree(OH / "fixtures", self.fx)
        (self.fx / "search.json").write_text(json.dumps({"PerList": [
            {"StateID": "ZZ0000012", "FirstName": "Sam", "LastName": "Sample", "BirthYear": "1980"},
            {"StateID": "ZZ0000013", "FirstName": "Pat", "LastName": "Twin", "BirthYear": "1970"}, {"StateID": "ZZ0000014", "FirstName": "Pat", "LastName": "Twin", "BirthYear": "1971"},
            {"StateID": "ZZ0000015", "FirstName": "Samuel", "LastName": "Sample"}]}))
        con = store.connect(self.case / "datastore" / "case.db")
        tags.create_manual(con, "oedw-watchlist", "OEDW-Watchlist", "people to watch")
        self.a = store.person(con, "Taylor Q Moe", "ZZ0000011")[0]
        self.b = store.person(con, "Sam Sample")[0]                               # no state ID recorded: looked up by name
        self.c = store.person(con, "Pat Twin")[0]                                 # two educators have this name: not guessed
        self.d = store.person(con, "Nora Nobody")[0]
        for e in (self.a, self.b, self.c, self.d):
            tags.add_manual(con, e, "oedw-watchlist")
        self.other = store.person(con, "Untagged Person", "ZZ0000099")[0]
        con.commit(); con.close()

    def run_it(self, **kw):
        return runner.run(OH, self.case, {"tags": "OEDW-Watchlist", "fixture": str(self.fx), **kw})

    def q(self, sql, *a):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try: return con.execute(sql, a).fetchall()
        finally: con.close()

    def test_tagged_people_are_looked_up_by_id_or_name_and_the_rest_is_reported(self):
        out = self.run_it()
        self.assertNotIn("unchanged", out); self.assertEqual(out["selected"], "4 tagged: 1 by state ID, 3 by name")
        self.assertEqual(sorted(p.name for p in Path(out["folder"], "originals").glob("*")), ["profile-ZZ0000011.json", "profile-ZZ0000012.json"])
        md = evhelp_read(out["folder"])
        self.assertIn("Pat Twin: 2 educators have this name", md); self.assertIn("Nora Nobody: no public educator record", md)
        self.assertEqual(self.q("SELECT COUNT(*) FROM entity_tags WHERE tag_id='oedw-watchlist'")[0][0], 4)
        self.assertTrue(self.q("SELECT 1 FROM facts WHERE entity_id=? AND field='state_id' AND value='ZZ0000012'", self.b))        # the name lookup gave Sam Sample a state ID

    def test_a_second_run_fetches_only_what_is_new(self):
        first = self.run_it()
        n = self.q("SELECT COUNT(*) FROM facts")[0][0]; items = self.q("SELECT COUNT(*) FROM evidence")[0][0]
        second = self.run_it()
        self.assertTrue(second.get("unchanged")); self.assertEqual(second["ev_id"], "")
        self.assertEqual((self.q("SELECT COUNT(*) FROM facts")[0][0], self.q("SELECT COUNT(*) FROM evidence")[0][0]), (n, items))      # no new item, no new facts
        # the state publishes one more credential for Taylor Moe
        f = self.fx / "profile-ZZ0000011.json"; d = json.loads(f.read_text())
        d["credentials"]["MyCredentials"].append({"Title": "New License", "IssueDate": "2026-12-01T00:00:00", "ExpirationDate": "2031-12-01T00:00:00", "PublicStatus": "Active", "TeachingFields": []})
        f.write_text(json.dumps(d))
        third = self.run_it()
        self.assertEqual(third["facts"], 1)                                                                                                     # only the new record
        self.assertEqual(sorted(p.name for p in Path(third["folder"], "originals").glob("*")), ["profile-ZZ0000011.json"])

    def test_an_unknown_tag_is_refused_and_untagged_people_are_not_looked_up(self):
        with self.assertRaises(runner.ConnectorError): self.run_it(tags="no-such-tag")
        self.run_it()
        self.assertFalse(self.q("SELECT 1 FROM evidence_files WHERE path LIKE '%ZZ0000099%'"))

def evhelp_read(folder):
    sys.path.insert(0, str(ROOT / "tests")); import evhelp
    return evhelp.read(folder, "content.md")

if __name__ == "__main__":
    unittest.main()
