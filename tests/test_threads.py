import shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from datastore import actions, store, threads

def eml(mid, date, frm, to, subject, body, refs=""):
    h = f"Message-ID: <{mid}@example.org>\nDate: {date}\nFrom: {frm}\nTo: {to}\nSubject: {subject}\n" + (f"In-Reply-To: <{refs}@example.org>\nReferences: <{refs}@example.org>\n" if refs else "")
    return h + "Content-Type: text/plain; charset=utf-8\n\n" + body + "\n"

class Threads(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "datastore").mkdir()
        self.con = store.connect(self.tmp / "datastore" / "case.db")
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO actions(id,ref,kind,title,status,portal_ref,loaded_from) VALUES ('a1','R-1','records_request','Board contracts','new','PR-2025-0042','t')")
        self.con.execute("INSERT INTO actions(id,ref,kind,title,status,loaded_from) VALUES ('a2','R-2','records_request','Other','pending','t')")
        self.con.commit()
        self.mail = self.tmp / "mail"; self.mail.mkdir()
        (self.mail / "1.eml").write_text(eml("m1", "Mon, 01 Dec 2025 10:00:00 +0000", "Pat Reporter <pat@example.org>", "records@example.org", "Public records request PR-2025-0042", "Please provide the board contracts."))
        (self.mail / "2.eml").write_text(eml("m2", "Mon, 01 Dec 2025 11:00:00 +0000", "Records Office <records@example.org>", "pat@example.org", "Re: Public records request PR-2025-0042", "We have received your request and logged it.", "m1"))
        (self.mail / "3.eml").write_text(eml("m3", "Fri, 12 Dec 2025 09:00:00 +0000", "Records Office <records@example.org>", "pat@example.org", "Re: something else", "We need more time and will extend the deadline by ten days.", "m2"))
        (self.mail / "4.eml").write_text(eml("m4", "Mon, 15 Dec 2025 09:00:00 +0000", "Records Office <records@example.org>", "pat@example.org", "Re: something else", "Attached are the responsive records.", "m3"))
        (self.mail / "5.eml").write_text(eml("m5", "Tue, 16 Dec 2025 09:00:00 +0000", "Someone <x@example.org>", "pat@example.org", "Lunch", "Not about any request."))

    def kinds(self, aid="a1"):
        return [(r[0], r[1]) for r in self.con.execute("SELECT event_date, kind FROM action_events WHERE action_id=? ORDER BY event_date", (aid,))]

    def test_places_messages_by_portal_ref_then_replies_and_classifies(self):
        r = threads.import_path(self.con, self.mail, me=["pat@example.org"])
        self.assertEqual([e["kind"] for e in r["events"]], ["submitted", "acknowledged", "extension", "released"])
        self.assertEqual(self.kinds(), [("2025-12-01", "submitted"), ("2025-12-01", "acknowledged"), ("2025-12-12", "extension"), ("2025-12-15", "released")])
        self.assertEqual([u["subject"] for u in r["unmatched"]], ["Lunch"])                   # never guessed
        a = self.con.execute("SELECT status, last_contact FROM actions WHERE id='a1'").fetchone()
        self.assertEqual((a[0], a[1]), ("pending", "2025-12-15"))                              # submitted moved it from new

    def test_reimport_adds_nothing(self):
        threads.import_path(self.con, self.mail, me=["pat@example.org"])
        r = threads.import_path(self.con, self.mail, me=["pat@example.org"])
        self.assertEqual((len(r["events"]), r["skipped"]), (0, 4))
        self.assertEqual(len(self.kinds()), 4)

    def test_dry_run_writes_nothing(self):
        r = threads.import_path(self.con, self.mail, me=["pat@example.org"], dry_run=True)
        self.assertEqual(len(r["events"]), 4)
        self.assertEqual(self.kinds(), [])

    def test_explicit_action_takes_everything_and_unknown_action_is_an_error(self):
        r = threads.import_path(self.con, self.mail, action_ref="R-2", me=["pat@example.org"])
        self.assertEqual((len(r["events"]), len(r["unmatched"])), (5, 0))
        self.assertEqual(len(self.kinds("a2")), 5)
        with self.assertRaises(ValueError):
            threads.import_path(self.con, self.mail, action_ref="nope")

    def test_second_message_of_mine_is_a_followup_and_mbox_is_read(self):
        (self.mail / "6.eml").write_text(eml("m6", "Mon, 05 Jan 2026 09:00:00 +0000", "pat@example.org", "records@example.org", "Following up on PR-2025-0042", "Any update?"))
        threads.import_path(self.con, self.mail, me=["pat@example.org"])
        self.assertIn(("2026-01-05", "followup_sent"), self.kinds())
        box = self.tmp / "all.mbox"
        box.write_text("From pat@example.org Mon Dec  1 10:00:00 2025\n" + (self.mail / "1.eml").read_text().replace("m1@", "mb1@") + "\n")
        self.assertEqual([m["message_id"] for m in threads.read(box)], ["<mb1@example.org>"])

    def test_classify_wording(self):
        c = lambda t: threads.classify(t, False, False)
        self.assertEqual(c("Your request is denied under an exemption"), "denied")
        self.assertEqual(c("Could you clarify which records you mean?"), "clarification")
        self.assertEqual(c("The estimated cost of copies is $40; a deposit is required"), "fee_estimate")
        self.assertEqual(c("We are still working on it"), "status_update")
