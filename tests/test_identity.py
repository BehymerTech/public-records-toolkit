import json, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import identity, ingest, store, enrich

class Identity(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        self.con = store.connect(self.case / "datastore" / "case.db"); self.addCleanup(self.con.close)
        for i, z in enumerate(("45402", "45406", "45410", "45415")):                     # the case's own area: Riverton, 454xx
            store.add_fact(self.con, store.add_entity(self.con, "Person", f"Pat Twinley{'I' * (i + 1)}"), "home_address", f"{i + 1} Main St, Riverton, OH {z}")
        self.ada = store.add_entity(self.con, "Person", "Ada Quennell")                   # no address of her own
        self.bram = store.add_entity(self.con, "Person", "Bram Dunmorrow")
        store.add_fact(self.con, self.bram, "home_address", "7 Elm St, Riverton, OH 45420")
        store.add_fact(self.con, self.bram, "full_name", "Bram Orla Dunmorrow")
        self.con.commit()

    def test_the_case_area_is_its_zip_regions_and_their_neighbours(self):
        self.assertEqual(identity.case_area(self.con), {"453", "454", "455"})

    def test_an_address_or_middle_name_that_is_someone_elses_is_a_conflict(self):
        far = "Agent: ADA QUENNELL 12 Lake Rd Lakeport OH 43614"
        self.assertIn("Lakeport OH 43614", identity.check_record(self.con, self.ada, far))
        self.assertEqual(identity.check_record(self.con, self.ada, "Ada Quennell, 3 Oak St, Riverton, OH 45315"), "")           # a neighbouring ZIP region is the case's area
        self.assertIn("elsewhere", identity.check_record(self.con, self.bram, "Bram Dunmorrow 1 Pier St Lakeport OH 43604"))
        self.assertEqual(identity.check_record(self.con, self.bram, "Bram Dunmorrow 2 Elm St Riverton OH 45420"), "")
        self.assertIn("Bram Ines Dunmorrow", identity.check_record(self.con, self.bram, "signed by Bram Ines Dunmorrow"))
        self.assertEqual(identity.check_record(self.con, self.bram, "signed by Bram O. Dunmorrow"), "")
        self.assertEqual(identity.check_record(self.con, self.ada, "Ada Quennell spoke at the meeting"), "")

    def test_a_proposal_about_someone_else_is_never_applied(self):
        ev = self.con.execute("SELECT ev_id FROM evidence LIMIT 1").fetchone()[0]
        self.con.execute("UPDATE evidence_files SET text_md=? WHERE ev_id=? AND rowid=(SELECT MIN(rowid) FROM evidence_files WHERE ev_id=?)",
                         ("Agent/Registrant Information ADA QUENNELL 12 LAKE RD LAKEPORT OH 43614", ev, ev))
        self.con.execute("UPDATE evidence_files SET role='text' WHERE ev_id=?", (ev,))
        aid = store.new_id()
        self.con.execute("INSERT INTO actions(id,ref,kind,title,status,updated,created) VALUES (?,?,?,?,?,?,?)", (aid, "DOC-X", "follow_up", "t", "new", "2026-01-01", "2026-01-01"))
        out = enrich.process(self.con, aid, [{"type": "fact", "entity": self.ada, "field": "address_on_filing", "value": "12 LAKE RD LAKEPORT OH 43614", "confidence": "high",
                                              "evidence": ev, "quote": "ADA QUENNELL 12 LAKE RD LAKEPORT OH 43614"}])
        self.assertEqual(out["applied"], 0)
        conf, reason = self.con.execute("SELECT confidence, reason FROM ai_enrichments WHERE action_id=?", (aid,)).fetchone()
        self.assertEqual(conf, "low"); self.assertIn("probably a different person", reason)

    def test_a_document_naming_someone_elses_address_notes_no_mention(self):
        work = self.tmp / "work"; (work / "text").mkdir(parents=True)
        (work / "text" / "a.txt").write_text("Statutory agent: ADA QUENNELL\n12 LAKE RD\nLAKEPORT OH 43614\n\nBram Dunmorrow attended.\n")
        pdf = self.tmp / "a.pdf"; pdf.write_bytes(b"%PDF-1.4\n%%EOF")
        ents = [{"n": "Ada Quennell", "t": "Person", "id": self.ada}, {"n": "Bram Dunmorrow", "t": "Person", "id": self.bram, "z": ["45420"], "m": ["orla"]}]
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "file-evidence", capture_output=True, text=True,
                           input=json.dumps({"file": str(pdf), "work_dir": str(work), "entities": ents, "case_area": ["453", "454", "455"]}))
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual([f["name"] for f in out["facts"] if f["field"] == "mention"], ["Bram Dunmorrow"])
        self.assertIn("Same name, probably someone else", out["evidence"]["content_md"]); self.assertIn("Lakeport OH 43614".upper(), out["evidence"]["content_md"].upper())

    def test_held_names_are_not_matched_until_asked_and_then_follow_the_same_rules(self):
        from datastore import accountchrome, mentions
        self.assertEqual(accountchrome.hard_leaks("Bram Varga 11 mutual friends"), [])
        self.assertEqual(accountchrome.hard_leaks("3 Unread Chats Ada Twinley Waiting for this message. See all in Messenger"), ["see all in messenger", "unread chats", "waiting for this message"])
        work = self.tmp / "w"; (work / "text").mkdir(parents=True)
        (work / "text" / "a.txt").write_text("Bram Dunmorrow 2 Elm St Riverton OH 45420\nAda Quennell 12 Lake Rd Lakeport OH 43614\n")
        pdf = self.tmp / "b.pdf"; pdf.write_bytes(b"%PDF-1.4\n%%EOF")
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "file-evidence", capture_output=True, text=True,
                           input=json.dumps({"file": str(pdf), "work_dir": str(work), "hold_names": "chats may remain", "entities": [{"n": "Bram Dunmorrow", "t": "Person", "id": self.bram}]}))
        out = json.loads(p.stdout)
        self.assertEqual([f for f in out["facts"] if f["field"] == "mention"], [])
        self.assertIn("not matched yet: chats may remain", out["evidence"]["content_md"])
        ev = self.con.execute("SELECT ev_id FROM evidence LIMIT 1").fetchone()[0]
        self.con.execute("DELETE FROM facts WHERE source_evidence=? AND field='mention'", (ev,))
        self.con.execute("UPDATE evidence_files SET role='text', text_md=? WHERE ev_id=?", ((work / "text" / "a.txt").read_text(), ev))
        r = mentions.match(self.con, ev)
        self.assertEqual((r["added"], [n for n, _ in r["skipped"]]), (1, ["Ada Quennell"]))
        self.assertEqual(mentions.match(self.con, ev)["already"], 1)

    def test_the_ai_is_told_whether_it_has_the_whole_text(self):
        from datastore import aiqueue
        ev = self.con.execute("SELECT ev_id FROM evidence LIMIT 1").fetchone()[0]
        self.con.execute("UPDATE evidence_files SET role='text', text_md=? WHERE ev_id=?", ("x" * 50, ev))
        self.assertIn("complete stored text", aiqueue.evidence_text(self.con, [ev])[0]["text_note"])
        self.assertIn("only the first 10 are given", aiqueue.evidence_text(self.con, [ev], limit=10)[0]["text_note"])

class CasePath(unittest.TestCase):
    def test_an_option_or_a_missing_case_folder_is_refused_not_created(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        with self.assertRaises(ValueError): store.connect(tmp / "--help" / "datastore" / "case.db")
        with self.assertRaises(FileNotFoundError): store.connect(tmp / "no-such-case" / "datastore" / "case.db")
        self.assertFalse((tmp / "--help").exists() or (tmp / "no-such-case").exists())
        store.connect(tmp / "datastore" / "case.db").close()                             # an existing case folder gets its datastore

if __name__ == "__main__":
    unittest.main()
