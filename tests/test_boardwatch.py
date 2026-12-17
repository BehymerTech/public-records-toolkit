import base64, datetime as dt, io, json, shutil, sqlite3, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import boardwatch, doctext, ingest, store, sweeps
from runner import run as runner

JOB = ROOT / "connectors" / "tools" / "board-watch"
SITE = "https://go.boarddocs.com/zz/riverton/Board.nsf"

def docx(paragraphs):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                   + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs) + "</w:body></w:document>")
    return b.getvalue()

class Text(unittest.TestCase):
    def test_docx_xlsx_html(self):
        self.assertEqual(doctext.text(docx(["Hello", "Quennell, Orla"]), "a.docx"), ("Hello\nQuennell, Orla", "docx"))
        self.assertEqual(doctext.text(b"<html><body><p>A</p><p>B &amp; C</p></body></html>", "x.html")[0], "A\nB & C")
        self.assertEqual(doctext.text(b"Last,First\nTwinley,Pat\n", "s.csv"), ("Last,First\nTwinley,Pat\n", "csv"))
        self.assertEqual(doctext.text(b"\x00\x01binary", "x.bin")[1], "unsupported")

class Patterns(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.db = self.tmp / "case.db"
        self.con = store.connect(self.db); self.addCleanup(self.con.close)

    def test_name_forms_and_variants(self):
        con = self.con
        boardwatch.save_term(con, "Quentin Quillon-Ashdown")
        boardwatch.save_term(con, "Twinley, Pat", note="former principal")
        boardwatch.save_term(con, "pump station", kind="words")
        sweeps.save_variant(con, "Ashdown-Quillon, Quentin", "Quillon-Ashdown, Quentin")
        with self.assertRaises(ValueError):
            boardwatch.save_term(con, "Cher")
        pats = boardwatch.patterns(con)
        text = ("Approve hire: Quillon Ashdown, Quentin, Teacher\nSupplemental: Quentin J. Quillon-Ashdown, $1,200\fBand camp: Ashdown-Quillon Quentin\n"
                "PAT TWINLEY retired\nTwinley, Patricia (not a match)\nRepair of the Pump  Station\nQuentin Smith and Pat Quillon\n")
        got = boardwatch.search_text(text, pats)
        self.assertEqual(sorted((t, p) for t, p, _ in got), sorted([("Quentin Quillon-Ashdown", 1), ("Quentin Quillon-Ashdown", 1), ("Quentin Quillon-Ashdown", 2),
                                                                    ("Twinley, Pat", 2), ("pump station", 2)]))

class Job(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        self.db = self.case / "datastore" / "case.db"
        ingest.build(self.case, self.db)
        con = store.connect(self.db)
        self.wid = boardwatch.create(con, "riverton", "boarddocs", SITE, "ZZCOMMITTEE1", (dt.date.today() - dt.timedelta(days=30)).isoformat(), "Riverton board")
        boardwatch.save_term(con, "Orla Quennell"); boardwatch.save_term(con, "Bram Dunmorrow")
        con.commit(); con.close()
        self.day = (dt.date.today() - dt.timedelta(days=3)).strftime("%Y%m%d")

    def fixture(self, agenda_extra=""):
        att = docx(["Supplemental contracts", "Quennell, Orla  Assistant coach  $1,500", "Nemo, Cato  Band  $900"])
        print_html = (f"<html><body><h1>Regular Meeting</h1><p>E.1 Personnel: approve the supplemental contracts</p>{agenda_extra}"
                      f'<a href="/zz/riverton/Board.nsf/files/ABCDEF123456/$file/Supplementals.docx">Supplementals (12 KB)</a></body></html>')
        http = {SITE + "/Public?open": "", "POST " + SITE + "/BD-GetMeetingsList?open": json.dumps([{"numberdate": self.day, "unique": "MTG000000001", "name": "Regular Meeting"}]),
                SITE + "/PRINT-AgendaDetailed?open&id=MTG000000001": print_html,
                "https://go.boarddocs.com/zz/riverton/Board.nsf/files/ABCDEF123456/$file/Supplementals.docx": {"b64": base64.b64encode(att).decode()}}
        f = self.tmp / "fx.json"; f.write_text(json.dumps({"http": http})); return f

    def q(self, sql, *a):
        c = sqlite3.connect(self.db)
        try: return c.execute(sql, a).fetchall()
        finally: c.close()

    def test_new_meeting_then_unchanged_then_amended(self):
        out = runner.run_job(JOB, self.case, {"watch": "riverton", "fixture": str(self.fixture())})
        self.assertEqual((out["meetings"], out["files"], out["new_hits"], out["tasks"]), (1, 1, 1, ["WATCH-riverton-1"]))
        ev = out["filed"]
        self.assertTrue(self.q("SELECT 1 FROM evidence_files WHERE ev_id=? AND role='original' AND path LIKE '%Supplementals.docx'", ev))
        h = self.q("SELECT term, file, excerpt, url FROM board_watch_hits")
        self.assertEqual(h[0][0], "Orla Quennell"); self.assertIn("Assistant coach", h[0][2]); self.assertTrue(h[0][3].endswith("Supplementals.docx"))
        t = self.q("SELECT a.title, a.next_step, p.ref, a.source_evidence FROM actions a JOIN actions p ON p.id=a.parent_id WHERE a.ref='WATCH-riverton-1'")[0]
        self.assertIn("1 mention of Orla Quennell", t[0]); self.assertEqual((t[2], t[3]), ("WATCH-riverton", ev))
        self.assertEqual(self.q("SELECT meeting_key, files, hits FROM board_watch_meetings"), [("MTG000000001", 1, 1)])

        again = runner.run_job(JOB, self.case, {"watch": "riverton", "fixture": str(self.fixture())})
        self.assertEqual((again["filed"], again["new_hits"]), ("", 0))

        amended = runner.run_job(JOB, self.case, {"watch": "riverton", "fixture": str(self.fixture("<p>E.2 Resignation: Bram Dunmorrow, teacher</p>"))})
        self.assertEqual((amended["new_hits"], amended["tasks"]), (1, ["WATCH-riverton-2"]))      # Quennell is not reported twice
        self.assertIn("(amended)", self.q("SELECT title FROM actions WHERE ref='WATCH-riverton-2'")[0][0])
        self.assertEqual(len(self.q("SELECT ev_ids FROM board_watch_meetings")[0][0].split("; ")), 2)

    def test_diligent_agenda_and_linked_sheet(self):
        import urllib.parse
        base = "https://riverton.community.diligentoneplatform.com"
        start = (dt.date.today() - dt.timedelta(days=20)).isoformat()
        con = store.connect(self.db)
        boardwatch.create(con, "riverton-new", "diligent", base, "", start)
        con.commit(); con.close()
        q = urllib.parse.urlencode({"from": start, "to": (dt.date.today() + dt.timedelta(days=60)).isoformat()})
        sheet = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit#gid=42"
        http = {f"{base}/Services/MeetingsService.svc/meetings?{q}": [{"Id": 77, "MeetingDate": (dt.date.today() - dt.timedelta(days=2)).isoformat(), "CleanName": "Regular Meeting", "Published": True}],
                f"{base}/Services/MeetingsService.svc/meetings/77/meetingDocuments": {"Documents": [{"Name": "Agenda", "DocumentType": 1, "Html": f'<p>Personnel: Bram Dunmorrow, resignation</p><p><a href="{sheet}">Supplementals</a></p>'}]},
                "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/export?format=csv&gid=42": "Last,First,Position\nQuennell,Orla,Coach\n"}
        f = self.tmp / "dl.json"; f.write_text(json.dumps({"http": http}))
        out = runner.run_job(JOB, self.case, {"watch": "riverton-new", "fixture": str(f)})
        self.assertEqual((out["meetings"], out["files"], out["new_hits"]), (1, 1, 2))
        self.assertEqual(sorted(r[0] for r in self.q("SELECT term FROM board_watch_hits")), ["Bram Dunmorrow", "Orla Quennell"])
        self.assertEqual(runner.run_job(JOB, self.case, {"watch": "riverton-new", "fixture": str(f)})["filed"], "")

    def test_withheld_words_are_blanked_in_mentions(self):
        from datastore import caserules
        con = store.connect(self.db)
        caserules.add(con, "withhold_term", "term", "Nemo", "", "a student", "test")
        boardwatch.save_term(con, "band", kind="words")
        con.commit(); con.close()
        runner.run_job(JOB, self.case, {"watch": "riverton", "fixture": str(self.fixture())})
        ex = [r[0] for r in self.q("SELECT excerpt FROM board_watch_hits WHERE term='band'")]
        self.assertTrue(any("[withheld], Cato" in e for e in ex)); self.assertFalse(any("Nemo" in e for e in ex))

if __name__ == "__main__":
    unittest.main()
