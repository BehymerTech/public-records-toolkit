import json, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store, sweeps
from runner import run as runner

JOB = ROOT / "connectors" / "tools" / "staff-sweep"

ROSTER = """Location,First,Last,Title
Riverton High,Orla,Quennell,SCHOOL NURSE
Riverton High,Bram,Dunmorrow,TEACHER
Riverton Middle,Pat,Twinley,TEACHER
Riverton Middle,Ines,Varga,PRINCIPAL
Riverton Middle,Wren,Ashdown,SCHOOL COUNSELOR
Riverton Middle,Cato,Nemo,TEACHER
Riverton High,Ada,Brannagh,CUSTODIAN
Riverton High,Quentin,Quillon-Ashdown,TEACHER
"""

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"
        ingest.build(self.case, self.db)
        self.fx = self.tmp / "fx"; shutil.copytree(JOB / "fixtures", self.fx)

    def con(self):
        c = store.connect(self.db); self.addCleanup(c.close); return c

    def q(self, sql, *a):
        c = sqlite3.connect(self.db)
        try: return c.execute(sql, a).fetchall()
        finally: c.close()

    def agenda(self, con, text):
        """An evidence item whose text prints state IDs next to names, as board agendas do."""
        con.execute("INSERT INTO evidence(ev_id,title,folder) VALUES ('EV-9001','Board agenda (test)','evidence/items/EV-9001')")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f9001','EV-9001','evidence/items/EV-9001/agenda.txt','text',?)", (text,))
        store.rebuild_search(con)

class Roster(unittest.TestCase):
    def test_csv_with_one_name_column_and_html_table(self):
        rows = sweeps.parse_roster("Name,Position,Building,Phone\n\"Quennell, Orla\",School Nurse,Riverton High,555\nBram Dunmorrow Jr.,Teacher,,\n")
        self.assertEqual([(r["last"], r["first"], r["title"], r["location"]) for r in rows],
                         [("Quennell", "Orla", "School Nurse", "Riverton High"), ("Dunmorrow", "Bram", "Teacher", "")])
        self.assertEqual(rows[0]["extra"], {"Phone": "555"})
        page = "<html><table><tr><th>Location</th><th>First</th><th>Last</th><th>Title</th></tr><tr><td>Riverton&nbsp;High</td><td>Orla</td><td><b>Quennell</b></td><td>NURSE</td></tr></table>"
        self.assertEqual(sweeps.parse_roster(page, "dir.html")[0]["last"], "Quennell")
        with self.assertRaises(ValueError):
            sweeps.parse_roster("a,b\n1,2\n")

    def test_judge(self):
        rl = [{"title_pattern": "NURSE", "credential_pattern": "School Nurse", "note": ""}]
        cur = ("credential", "School Nurse License", "fields: ; issued 2020-07-01; expires 2099-06-30; status Active")
        old = ("credential", "School Nurse License", "fields: ; issued 2010-07-01; expires 2015-06-30; status Expired")
        self.assertEqual(sweeps.judge("SCHOOL NURSE", [cur, ("public_discipline", "none shown", "")], rl, "2026-12-16")[0], "ok")
        self.assertEqual(sweeps.judge("SCHOOL NURSE", [old], rl, "2026-12-16")[0], "no_role_credential")
        f, d, _ = sweeps.judge("TEACHER", [("credential", "Teacher License", "issued 2010-07-01; expires 2099-06-30; status Revoked"), ("license_gap", "2024", "")], rl, "2026-12-16")
        self.assertEqual(f, "credential_action,license_gap")
        self.assertIn("Revoked", d)

class Sweep(Base):
    def make(self):
        con = self.con()
        sweeps.save_variant(con, "Quillon-Ashdown, Quentin", "Ashdown-Quillon, Quentin", "hyphen order varies")
        sid = sweeps.create(con, "Riverton staff", "Riverton certified staff", title_filter="NURSE|TEACHER|PRINCIPAL|COUNSELOR", actor="tester")
        out = sweeps.add_members(con, sid, sweeps.parse_roster(ROSTER), actor="tester")
        # a board agenda prints Ines Varga's ID, and wrongly prints a near-namesake's ID next to Bram Dunmorrow
        self.agenda(con, "F12 Varga, Ines Principal, Riverton Middle ZZ0000205\nF13 Dunmorrow, Bram Teacher ZZ0000207\n")
        con.commit()
        return sid, out

    def run_job(self, **kw):
        return runner.run_job(JOB, self.case, {"sweep": "riverton-staff", "fixture": str(self.fx), **kw})

    def test_roster_filters_and_variants(self):
        sid, out = self.make()
        self.assertEqual(out, {"added": 7, "filtered": 1, "already": 0})
        self.assertEqual(self.q("SELECT last, first, roster_name FROM sweep_members WHERE roster_name!=''"), [("Ashdown-Quillon", "Quentin", "Quillon-Ashdown, Quentin")])
        con = self.con()
        self.assertEqual(sweeps.add_members(con, sid, sweeps.parse_roster(ROSTER))["already"], 7)
        self.assertEqual(self.q("SELECT ref, status FROM actions WHERE loaded_from='sweeps'"), [("SWEEP-riverton-staff", "pending")])

    def test_job_identifies_looks_up_and_flags(self):
        self.make()
        out = self.run_job()
        got = {r[0]: r[1:] for r in self.q("SELECT last, match, state_id, flag FROM sweep_members")}
        self.assertEqual(got["Quennell"], ("matched", "ZZ0000201", "ok"))
        self.assertEqual(got["Dunmorrow"], ("matched", "ZZ0000202", "discipline"))          # the wrongly printed ID was refused: the name search settled it
        self.assertEqual(got["Twinley"][:2], ("ambiguous", ""))
        self.assertEqual(got["Varga"], ("matched", "ZZ0000205", "ok"))                         # found only through the printed ID, checked against the source
        self.assertEqual(got["Ashdown"], ("matched", "ZZ0000206", "no_role_credential"))
        self.assertEqual(got["Nemo"][:2], ("no_record", ""))
        self.assertIn("EV-9001", self.q("SELECT match_basis FROM sweep_members WHERE last='Varga'")[0][0])
        self.assertTrue(self.q("SELECT 1 FROM sweep_events WHERE text LIKE '%ZZ0000207%not used%'"))
        self.assertEqual(len(json.loads(self.q("SELECT candidates FROM sweep_members WHERE last='Twinley'")[0][0])), 2)
        self.assertTrue(out["filed"])
        self.assertIsNone(out["task"])                                                           # the first check opens nothing
        self.assertTrue(self.q("SELECT 1 FROM facts f JOIN sweep_members m ON m.entity_id=f.entity_id WHERE m.last='Quennell' AND f.field='credential'"))

        # a second run with nothing new files nothing and changes nothing
        again = self.run_job()
        self.assertEqual((again["filed"], again["changed"]), ([], []))

        # the nurse's record later shows discipline: the re-check opens a sub-task under the sweep's task
        p = json.loads((self.fx / "profile-ZZ0000201.json").read_text()); p["discipline"]["HasPublicDiscipline"] = True
        (self.fx / "profile-ZZ0000201.json").write_text(json.dumps(p))
        third = self.run_job()
        self.assertEqual(third["task"], "SWEEP-riverton-staff-1")
        self.assertIn("Quennell", third["changed"][0])
        parent = self.q("SELECT id FROM actions WHERE ref='SWEEP-riverton-staff'")[0][0]
        self.assertEqual(self.q("SELECT parent_id, status FROM actions WHERE ref='SWEEP-riverton-staff-1'"), [(parent, "new")])

    def test_a_person_settles_ambiguity_and_it_sticks(self):
        self.make()
        self.run_job(look_up="none")
        con = self.con()
        mid = con.execute("SELECT id FROM sweep_members WHERE last='Twinley'").fetchone()[0]
        with self.assertRaises(ValueError):
            sweeps.set_match(con, mid, "nope")
        sweeps.set_match(con, mid, "ZZ0000204", note="born 1988 per the roster", actor="tester")
        sweeps.review(con, mid, "cleared", "checked", actor="tester")
        con.commit()
        self.run_job()
        self.assertEqual(self.q("SELECT match, state_id, match_manual, flag, review_status FROM sweep_members WHERE id=?", mid), [("matched", "ZZ0000204", 1, "ok", "cleared")])
        self.assertIn("set by tester", self.q("SELECT match_basis FROM sweep_members WHERE id=?", mid)[0][0])
        csv_text = sweeps.export_csv(con, con.execute("SELECT id FROM sweeps").fetchone()[0])
        self.assertTrue(csv_text.startswith("last,first,title"))
        self.assertIn("Twinley,Pat,TEACHER", csv_text)

    def test_import_earlier_results(self):
        con = self.con()
        sid = sweeps.create(con, "old", "Earlier sweep")
        out = sweeps.import_results(con, sid, "flag,name,title,location,match,state_id,current_credentials,review_status,review_note,pap_status\n"
                                    "FLAGGED,\"Quennell, Orla\",NURSE,Riverton High,MATCH (state ID printed on board item),ZZ0000201,School Nurse,historical,old matter,ok\n"
                                    ",\"Twinley, Pat\",TEACHER,,AMBIGUOUS (2),,,,,\n,\"Nemo, Cato\",TEACHER,,NO PUBLIC RECORD,,,needs a look,,\n"
                                    ",\"Ashdown, Wren\",COUNSELOR,,PROBABLE MATCH (only one with a current credential),ZZ0000206,,,,\n,\"Varga, Ines\",,,RECORD WITHOUT PUBLIC STATE ID,,,,,\n")
        con.commit()
        self.assertEqual(out, {"added": 5, "updated": 0})
        rows = {r[0]: r[1:] for r in self.q("SELECT last, match, state_id, review_status, review_note, extra FROM sweep_members")}
        self.assertEqual(rows["Quennell"][:4], ("matched", "ZZ0000201", "historical", "old matter"))
        self.assertEqual(json.loads(rows["Quennell"][4]), {"flag": "FLAGGED", "pap_status": "ok"})
        self.assertEqual(rows["Twinley"][0], "ambiguous")
        self.assertEqual(rows["Ashdown"][:2], ("matched", "ZZ0000206"))
        self.assertEqual(rows["Varga"][0], "no_record")
        self.assertEqual(rows["Nemo"][2:4], ("open", "needs a look"))                         # an unknown review wording is kept in the note
        self.assertTrue(sweeps.log_entry(con, sid, "Nemo", "Cato", "resolved via the roster export"))
        self.assertEqual(sweeps.import_results(con, sid, "name,title,location,match,state_id\n\"Nemo, Cato\",TEACHER,,MATCH,ZZ0000203\n")["updated"], 1)

if __name__ == "__main__":
    unittest.main()
