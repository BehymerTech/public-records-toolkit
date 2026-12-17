"""Emails in the dropbox: .eml and Outlook .msg read as text, filed as one item, attachments filed after it naming it. Invented names only."""
import sqlite3, shutil, sys, tempfile, unittest
from email.message import EmailMessage
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import yaml
import msgbuild
from datastore import doctext, ingest, mail
from runner import pipeline

CONN = ROOT / "connectors"

def eml(subject="Levy budget", body="Please see the attached memo about the Riverton levy.", attachments=(), html=None, inline=None):
    m = EmailMessage()
    m["From"] = "Orla Quennell <orla@example.org>"; m["To"] = "Bram Dunmorrow <bram@example.org>"; m["Cc"] = "ines@example.org"
    m["Subject"] = subject; m["Date"] = "Tue, 15 Dec 2026 10:00:00 -0500"; m["Message-ID"] = "<zz-1@example.org>"
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    if inline:
        m.get_payload()[-1].add_related(inline, maintype="image", subtype="png", cid="<logo1>")
    for a in attachments:
        if isinstance(a, EmailMessage):
            m.add_attachment(a)
        else:
            name, data, mt, st = a
            m.add_attachment(data, maintype=mt, subtype=st, filename=name)
    return m.as_bytes()

class Reading(unittest.TestCase):
    def test_an_eml_gives_headers_attachment_list_and_the_plain_message(self):
        data = eml(attachments=[("memo.txt", b"Memo text about the levy, long enough to read.", "text", "plain")], html="<p>HTML version</p>")
        t, mode = doctext.text(data, "levy.eml")
        self.assertEqual(mode, "email")
        for line in ("From: Orla Quennell <orla@example.org>", "To: Bram Dunmorrow <bram@example.org>", "Cc: ines@example.org", "Subject: Levy budget",
                     "Date: 2026-12-15T10:00:00-05:00", "Attachments: memo.txt (46 bytes)", "Please see the attached memo about the Riverton levy."):
            self.assertIn(line, t)
        self.assertNotIn("HTML version", t)                                   # the plain version is the message; the HTML copy is not repeated

    def test_html_only_mail_is_read_as_text_and_small_body_pictures_are_not_kept(self):
        m = EmailMessage(); m["From"] = "wren@example.org"; m["Subject"] = "Agenda"
        m.set_content("<p>Agenda for <b>Thursday</b></p>", subtype="html")
        m.add_related(b"\x89PNG tiny logo", maintype="image", subtype="png", cid="<logo1>")
        m.add_attachment(b"\x89PNG" + b"x" * 40000, maintype="image", subtype="png", filename="screenshot.png")
        r = mail.parse(m.as_bytes(), "a.eml")
        self.assertEqual((r["body"], r["body_kind"]), ("Agenda for Thursday", "html"))
        self.assertEqual([a["name"] for a in r["attachments"]], ["screenshot.png"])
        self.assertIn("logo", r["skipped"][0][1])

    def test_an_attached_message_comes_back_as_its_own_eml(self):
        inner = EmailMessage(); inner["From"] = "cato@example.org"; inner["Subject"] = "Earlier: the plan"; inner.set_content("Inner message body.")
        r = mail.parse(eml(attachments=[inner]), "a.eml")
        self.assertEqual([(a["name"], a["type"]) for a in r["attachments"]], [("Earlier_ the plan.eml", "message/rfc822")])
        self.assertIn("Inner message body.", mail.as_text(mail.parse(r["attachments"][0]["data"], "x.eml")))

    def test_an_outlook_msg_gives_recipients_date_body_and_attachments(self):
        big = bytes(range(256)) * 400                                           # over 4 KB: stored in ordinary sectors, not the mini stream
        inner = dict(subject="Earlier plan", sender=("Bram Dunmorrow", "bram@example.org"), body="Inner body.", attachments=[{"name": "inner.txt", "data": b"inner attachment", "mime": "text/plain"}])
        data = msgbuild.build(subject="Levy budget", sender=("Orla Quennell", "orla@example.org"), to=[("Ines Twinley", "ines@example.org")], cc=[("Wren Varga", "wren@example.org")],
                              body="Please see the attached budget.", date="2026-12-15T15:00:00+00:00",
                              attachments=[{"name": "budget.pdf", "data": b"%PDF-1.4 " + big, "mime": "application/pdf"},
                                           {"name": "logo.png", "data": b"\x89PNG small", "mime": "image/png", "cid": "logo1"},
                                           {"name": "fwd.msg", "message": inner}])
        r = mail.parse(data, "levy.msg")
        self.assertEqual(r["headers"]["from"], "Orla Quennell <orla@example.org>")
        self.assertEqual((r["headers"]["to"], r["headers"]["cc"]), ("Ines Twinley <ines@example.org>", "Wren Varga <wren@example.org>"))
        self.assertEqual((r["headers"]["subject"], r["headers"]["date"]), ("Levy budget", "2026-12-15T15:00:00+00:00"))
        self.assertEqual(r["body"], "Please see the attached budget.")
        self.assertEqual([a["name"] for a in r["attachments"]], ["budget.pdf", "fwd.eml"])
        self.assertEqual(r["attachments"][0]["data"], b"%PDF-1.4 " + big)
        self.assertEqual([n for n, _ in r["skipped"]], ["logo.png"])
        inner_r = mail.parse(r["attachments"][1]["data"], "fwd.eml")             # the Outlook message inside became a standard one, attachment and all
        self.assertEqual((inner_r["headers"]["from"], inner_r["body"]), ("Bram Dunmorrow <bram@example.org>", "Inner body."))
        self.assertEqual([(a["name"], a["data"]) for a in inner_r["attachments"]], [("inner.txt", b"inner attachment")])

    def test_msg_bodies_kept_only_as_html_or_compressed_rtf_are_read(self):
        h = mail.parse(msgbuild.build(subject="H", html="<p>Hi <b>there</b></p><p>Bye</p>"), "h.msg")
        self.assertEqual((h["body"], h["body_kind"]), ("Hi there\nBye", "html"))
        r = mail.parse(msgbuild.build(subject="R", rtf=r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\f0 Hello \b world\b0\par Second line caf\'e9}"), "r.msg")
        self.assertEqual((r["body"], r["body_kind"]), ("Hello world\nSecond line café", "rtf"))
        wrapped = r"{\rtf1\ansi\fromhtml1 {\*\htmltag19 <html>}{\*\htmltag50 <body>}\htmlrtf {\htmlrtf0 Hello from HTML\htmlrtf }{\*\htmltag72 <br>}\htmlrtf0 next line{\*\htmltag58 </body>}}"
        self.assertEqual(mail.parse(msgbuild.build(subject="W", rtf=wrapped), "w.msg")["body"], "Hello from HTML\nnext line")

    def test_damaged_or_non_mail_files_say_why(self):
        self.assertTrue(mail.text(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600, "bad.msg")[1].startswith("unreadable: damaged .msg"))
        self.assertTrue(mail.text(b"just some words", "x.eml")[1].startswith("unreadable: no message headers"))
        self.assertTrue(mail.text(msgbuild.compound({"Other": b"x"}), "y.msg")[1].startswith("unreadable: no message properties"))

@unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
class Dropbox(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
    def tearDown(self):
        shutil.rmtree(self.tmp)

    def evidence(self, ev):
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            row = con.execute("SELECT title, type, content_md FROM evidence WHERE ev_id=?", (ev,)).fetchone()
            ev_text = " ".join(str(r) for r in con.execute("SELECT detail FROM evidence_events WHERE ev_id=?", (ev,)))
            ftext = " ".join(r[0] or "" for r in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=?", (ev,)))
        finally:
            con.close()
        return row[0], row[1], row[2] + " " + ev_text, ftext

    def test_an_email_is_filed_then_its_attachments_each_naming_it(self):
        inner = EmailMessage(); inner["From"] = "cato@example.org"; inner["Subject"] = "Earlier note"
        inner.set_content("Earlier note body."); inner.add_attachment(b"Notes from the earlier meeting about the Riverton levy.", maintype="text", subtype="plain", filename="earlier.txt")
        data = eml(attachments=[("memo.txt", b"Memo text about the Riverton levy, long enough to read.", "text", "plain"),
                                ("setup.exe", b"MZ binary", "application", "octet-stream"), inner])
        pipeline.accept(self.case, "levy.eml", data, source={"provided": "Pat, by email to the investigator"})
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual(sorted((r["file"], r["status"]) for r in res), [("Earlier note.eml", "done"), ("earlier.txt", "done"), ("levy.eml", "done"), ("memo.txt", "done")])
        evs = {r["file"]: r["ev_id"] for r in res}
        title, kind, md, text = self.evidence(evs["levy.eml"])
        self.assertEqual((title, kind), ("Email: Levy budget (Orla Quennell <orla@example.org>, 2026-12-15)", "email"))
        self.assertIn("It has 3 attachment(s): each one the dropbox reads is filed as its own evidence item", md)
        self.assertNotIn("Warning", md)
        self.assertIn("Provided by: Pat, by email to the investigator", md)
        self.assertIn("Subject: Levy budget", text)
        self.assertIn("Please see the attached memo", text)
        _t, _k, md_memo, _ = self.evidence(evs["memo.txt"])
        self.assertIn(f"attachment 'memo.txt' of the email 'Levy budget' from Orla Quennell <orla@example.org>, dated 2026-12-15T10:00:00-05:00, filed as {evs['levy.eml']}", md_memo)
        self.assertIn("the email: Pat, by email to the investigator", md_memo)
        _t, _k, md_inner, _ = self.evidence(evs["earlier.txt"])                # two levels down: the attached message's own attachment
        self.assertIn(f"of the email 'Earlier note' from cato@example.org", md_inner)
        self.assertIn(f"filed as {evs['Earlier note.eml']}", md_inner)
        unpacked = next(e for e in pipeline.events(self.case) if e.get("pipeline") == "email" and e["ev_id"] == evs["levy.eml"])
        self.assertEqual([s["entry"] for s in unpacked["skipped"]], ["setup.exe"])
        self.assertEqual(list((self.case / "dropbox" / "inbox").glob("*")), [])

    def test_an_outlook_msg_is_filed_with_its_attachment(self):
        data = msgbuild.build(subject="Board packet", sender=("Ada Ashdown", "ada@example.org"), body="Packet attached.", date="2026-12-01T12:00:00+00:00",
                              attachments=[{"name": "packet.txt", "data": b"Board packet text, long enough to be read as text.", "mime": "text/plain"}])
        pipeline.accept(self.case, "packet.msg", data)
        res = {r["file"]: r for r in pipeline.run_all(self.case, CONN, log=lambda m: None)}
        self.assertEqual({k: v["status"] for k, v in res.items()}, {"packet.msg": "done", "packet.txt": "done"})
        self.assertEqual(self.evidence(res["packet.msg"]["ev_id"])[0], "Email: Board packet (Ada Ashdown <ada@example.org>, 2026-12-01)")
        self.assertIn(f"filed as {res['packet.msg']['ev_id']}", self.evidence(res["packet.txt"]["ev_id"])[2])

    def test_the_same_email_again_is_a_duplicate_and_unpacks_nothing(self):
        data = eml(attachments=[("memo.txt", b"Memo text about the Riverton levy, long enough to read.", "text", "plain")])
        pipeline.accept(self.case, "a.eml", data); pipeline.run_all(self.case, CONN, log=lambda m: None)
        pipeline.accept(self.case, "again.eml", data)
        self.assertEqual([r["status"] for r in pipeline.run_all(self.case, CONN, log=lambda m: None)], ["duplicate"])

    def test_a_zip_attached_to_an_email_keeps_the_email_in_its_entries_custody(self):
        import io, zipfile
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("minutes.txt", "Minutes of the Riverton board meeting, long enough to read.")
        pipeline.accept(self.case, "z.eml", eml(subject="Minutes", attachments=[("minutes.zip", b.getvalue(), "application", "zip")]))
        res = {r["file"]: r for r in pipeline.run_all(self.case, CONN, log=lambda m: None)}
        md = self.evidence(res["minutes.txt"]["ev_id"])[2]
        self.assertIn("unpacked from the zip minutes.zip", md)
        self.assertIn(f"the zip: attachment 'minutes.zip' of the email 'Minutes'", md)
        self.assertIn(f"filed as {res['z.eml']['ev_id']}", md)

    def test_an_existing_dropbox_learns_emails_once_and_a_removal_sticks(self):
        d = self.case / "config" / "pipelines"; d.mkdir(parents=True, exist_ok=True)
        old = {k: v for k, v in pipeline.DEFAULT.items()}; old["match"] = ["*.pdf", "*.txt"]
        (d / "pdf-dropbox.yaml").write_text(yaml.safe_dump(old, sort_keys=False))
        self.assertEqual(pipeline.load_all(self.case)[0]["match"], ["*.pdf", "*.txt", "*.eml", "*.msg"])
        y = yaml.safe_load((d / "pdf-dropbox.yaml").read_text())
        y["match"] = ["*.pdf", "*.txt"]                                          # someone takes emails out again
        (d / "pdf-dropbox.yaml").write_text(yaml.safe_dump(y, sort_keys=False))
        self.assertEqual(pipeline.load_all(self.case)[0]["match"], ["*.pdf", "*.txt"])

if __name__ == "__main__":
    unittest.main()
