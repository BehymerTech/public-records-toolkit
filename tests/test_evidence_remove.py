import shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import evidence_remove, ingest, store

class Remove(unittest.TestCase):
    def test_a_capture_nobody_relies_on_is_moved_aside_and_one_that_is_cited_is_refused(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        con = store.connect(case / "datastore" / "case.db")
        other = con.execute("SELECT ev_id FROM evidence ORDER BY ev_id LIMIT 1").fetchone()[0]                       # one the sample case cites
        ev, folder = "EV-9000", "investigation/evidence/items/EV-9000-page"
        (case / folder / "originals").mkdir(parents=True); (case / folder / "originals" / "p.pdf").write_bytes(b"%PDF-1.4")
        con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES (?,?,?,?)", (ev, "page", folder, ""))
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('f9','EV-9000','x','text','Log In')")
        from datastore import aiqueue
        aiqueue.add_task(con, "Review EV-9000 for findings", source_evidence=ev, ref="DOC-EV-9000")
        e = store.named(con, "Business", "Example Club")
        store.add_fact(con, e, "captured_page", "https://example.org", evidence=ev, loaded_from="web-capture")
        con.execute("INSERT INTO web_captures(id,url,ev_id,status,captured) VALUES ('w','https://example.org',?,'filed','2026-01-01')", (ev,)); con.commit()
        con.execute("UPDATE actions SET status='complete', review_state='rejected' WHERE ref='DOC-EV-9000'")     # worked and rejected: still only the system's own review task
        aid = con.execute("SELECT id FROM actions WHERE ref='DOC-EV-9000'").fetchone()[0]
        r = evidence_remove.remove(con, case, ev, "login page", "tester"); con.commit()
        self.assertEqual(r["facts_removed"], 1)
        self.assertIsNone(con.execute("SELECT 1 FROM evidence WHERE ev_id=?", (ev,)).fetchone())
        self.assertFalse((case / folder).exists()); self.assertTrue((Path(r["moved_to"]) / "REMOVED.json").exists())              # moved aside, not destroyed
        self.assertEqual(con.execute("SELECT status FROM web_captures WHERE id='w'").fetchone()[0], "removed")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref='DOC-EV-9000'").fetchone()[0], 0)        # the unworked review task went with it
        with self.assertRaises(ValueError):
            evidence_remove.remove(con, case, other, "no")
        with self.assertRaises(LookupError):
            evidence_remove.remove(con, case, "EV-9999", "no")

    def test_a_review_task_with_a_person_comment_stays_unless_removal_says_to_drop_it(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        con = store.connect(case / "datastore" / "case.db")
        folder = "investigation/evidence/items/EV-9001-x"; (case / folder).mkdir(parents=True)
        con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-9001','x',?, '')", (folder,))
        from datastore import aiqueue
        t = aiqueue.add_task(con, "Review EV-9001", source_evidence="EV-9001", ref="DOC-EV-9001")
        con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created) VALUES ('c1','action',?,'failed pull','joe','2026-01-01')", (t,)); con.commit()
        evidence_remove.remove(con, case, "EV-9001", "bad"); con.commit()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM comments WHERE id='c1'").fetchone()[0], 1)          # someone wrote on it: kept
        con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-9001','x',?, '')", (folder,))
        evidence_remove.remove(con, case, "EV-9001", "bad", with_review_task=True); con.commit()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref='DOC-EV-9001'").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM comments WHERE id='c1'").fetchone()[0], 0)

    def test_a_refused_removal_keeps_the_review_task_it_was_told_to_drop(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        con = store.connect(case / "datastore" / "case.db")
        folder = "investigation/evidence/items/EV-9002-x"; (case / folder).mkdir(parents=True)
        con.execute("INSERT INTO evidence(ev_id,title,folder,content_md) VALUES ('EV-9002','x',?, '')", (folder,))
        from datastore import aiqueue
        aiqueue.add_task(con, "Review EV-9002", source_evidence="EV-9002", ref="DOC-EV-9002")
        con.execute("INSERT INTO actions(id,ref,kind,title,source_evidence,status) VALUES ('b1','BIZ-1','follow_up','a check','EV-9002','complete')")
        con.execute("INSERT INTO findings(id,issue,record_ref,source_evidence) VALUES ('fi1','x','r9','EV-0001; EV-9002')"); con.commit()
        with self.assertRaises(ValueError):                                                            # a finding rests on it
            evidence_remove.remove(con, case, "EV-9002", "bad", with_review_task=True)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref='DOC-EV-9002'").fetchone()[0], 1)
        self.assertTrue((case / folder).exists())
        out = evidence_remove.remove(con, case, "EV-9002", "bad", force=True); con.commit()             # forced: the finding stays and stops citing it; the task is history
        self.assertEqual(out["uncited"], {"findings": 1})
        self.assertEqual(con.execute("SELECT source_evidence FROM findings WHERE id='fi1'").fetchone()[0], "EV-0001")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM actions WHERE ref='BIZ-1'").fetchone()[0], 1)
        self.assertIn("no_longer_cited_by", (Path(out["moved_to"]) / "REMOVED.json").read_text())

if __name__ == "__main__":
    unittest.main()
