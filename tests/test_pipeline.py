import sqlite3, importlib.util, json, shutil, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evhelp
from datastore import ingest, layout
from runner import pipeline, run as runner

CONN = ROOT / "connectors"

def tiny_pdf(text):
    """A one-page PDF with a text layer, written by hand so the tests need no PDF library."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objs += [f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()

class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
    def tearDown(self):
        shutil.rmtree(self.tmp)

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
    def test_dropped_pdf_becomes_evidence_with_text_and_moves_to_processed(self):
        pipeline.accept(self.case, "Budget memo.pdf", tiny_pdf("Example budget memo for the board"))
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual([r["status"] for r in res], ["done"])
        ev = res[0]["ev_id"]
        folder = next(layout.evidence_items_dir(self.case).glob(f"{ev}-*"))
        self.assertEqual(ingest.verify_manifest(folder), [])
        self.assertTrue((folder / "originals" / "Budget memo.pdf").read_bytes().startswith(b"%PDF"))                 # the original, byte for byte
        self.assertIn("Example budget memo for the board", evhelp.read(folder, "text/Budget memo.txt"))
        self.assertIn("1 page(s): 1 read from the text layer", evhelp.read(folder, "content.md"))
        self.assertTrue((self.case / "dropbox" / "processed" / f"{ev}--Budget memo.pdf").exists())
        self.assertEqual(list((self.case / "dropbox" / "inbox").glob("*")), [])
        steps = [(e["stage"], e["status"]) for e in pipeline.events(self.case) if e["file"] == "Budget memo.pdf"]
        self.assertEqual(steps, [("*", "running"), ("text", "running"), ("text", "done"), ("pay", "running"), ("pay", "done"), ("sos", "running"), ("sos", "done"), ("linkedin", "running"), ("linkedin", "done"), ("evidence", "running"), ("evidence", "done"), ("*", "done")])

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
    def test_a_file_dropped_while_a_run_is_working_is_filed_by_that_run(self):
        pipeline.accept(self.case, "first.pdf", tiny_pdf("First filing for the Riverton club"))
        real = pipeline.process_file
        def slow(case, root, pipe, f):                                  # the second upload lands while the first is being read; its own run finds the dropbox busy
            if f.name == "first.pdf":
                pipeline.accept(self.case, "second.pdf", tiny_pdf("Second filing for the Riverton club"))
                self.assertEqual(pipeline.run_all(self.case, CONN, log=lambda m: None), [])
            return real(case, root, pipe, f)
        pipeline.process_file = slow
        self.addCleanup(setattr, pipeline, "process_file", real)
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual(sorted((r["file"], r["status"]) for r in res), [("first.pdf", "done"), ("second.pdf", "done")])
        self.assertEqual(pipeline.counts(self.case)["inbox"], 0)

    def test_same_content_is_a_duplicate_and_a_broken_file_fails_with_a_reason(self):
        data = tiny_pdf("Example text that is long enough to count as a text layer")
        pipeline.accept(self.case, "a.pdf", data); pipeline.run_all(self.case, CONN, log=lambda m: None)
        pipeline.accept(self.case, "a copy.pdf", data); pipeline.accept(self.case, "broken.pdf", b"this is not a pdf")
        res = {r["file"]: r for r in pipeline.run_all(self.case, CONN, log=lambda m: None)}
        self.assertEqual(res["a copy.pdf"]["status"], "duplicate")
        self.assertEqual(res["broken.pdf"]["status"], "failed")
        self.assertTrue((self.case / "dropbox" / "failed" / "broken.pdf").exists())
        self.assertIn("readable PDF", (self.case / "dropbox" / "failed" / "broken.pdf.error.txt").read_text())
        self.assertEqual(pipeline.counts(self.case)["duplicates"], 0)                                       # duplicates are not stored anywhere
        self.assertFalse(list((self.case / "dropbox").rglob("a copy*")))
        dup = next(e for e in pipeline.events(self.case) if e["file"] == "a copy.pdf" and e["status"] == "duplicate")
        self.assertRegex(dup["ev_id"], r"^EV-\d{4}$"); self.assertIn(dup["ev_id"], dup["message"])        # the log links to the original evidence

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
    def test_a_file_already_filed_another_way_is_recognised_by_its_hash(self):
        data = tiny_pdf("Example text that is long enough to count as a text layer")
        pipeline.accept(self.case, "a.pdf", data); pipeline.run_all(self.case, CONN, log=lambda m: None)
        pipeline.log_path(self.case).unlink(missing_ok=True)                                                  # forget the dropbox's own history: only the evidence table remains
        pipeline.accept(self.case, "same again.pdf", data)
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual([r["status"] for r in res], ["duplicate"])
        self.assertRegex(res[0]["ev_id"], r"^EV-\d{4}$")

    def test_personnel_lists_load_pay_records_on_the_people_named_and_other_files_load_none(self):
        hr = ("Human Resources Report, December 14, 2021\n"
              "C17 Roe, Jane Teacher Supplemental 8/18/21 - 5/31/22 001 Example Elementary Student Council Advisor $426.52\n"
              "C18 Doe, Sam Temporary New Hire 8/10/15 001 Administration Substitute $9.65 Hourly NTE 65\n"
              "D4 Poe, Alex Rehire 8/24/21 Classified Annually $31,000.00\n")
        pipeline.accept(self.case, "HR_12-14-2021.txt", hr.encode()); pipeline.accept(self.case, "memo.txt", b"Lunch with Smith, Pat cost $12.00 and nothing else.")
        res = {r["file"]: r for r in pipeline.run_all(self.case, CONN, log=lambda m: None)}
        self.assertEqual({r["status"] for r in res.values()}, {"done"})
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            rows = con.execute("SELECT e.name, f.value, f.date FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field='pay_event' ORDER BY e.name").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [("Alex Poe", "$31,000.00", "2021-12-14"), ("Jane Roe", "$426.52", "2021-12-14"), ("Sam Doe", "$9.65", "2021-12-14")])

    def test_new_people_from_a_list_wait_in_one_review_and_place_names_are_never_people(self):
        from datastore import intake, store
        hr = ("Human Resources Report, December 14, 2021\n"
              "C17 Roe, Jane Teacher Supplemental 8/18/21 - 5/31/22 001 Example Elementary Student Council Advisor $426.52\n"
              "C18 Riverton, OH Supplemental Contract 8/18/21 Example Building $1,500.00\n"
              "C19 Analyst, Human Resources Hourly Step 3 $26.88\n"
              "C20 Roe, Jane Teacher Supplemental 001 Example Elementary Mentor $517.85\n"
              "C21 Roe, Jane Teacher Supplemental 001 Example Elementary Club Advisor $300.00\n")
        pipeline.accept(self.case, "HR_12-14-2021.txt", hr.encode())
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual([r["status"] for r in res], ["done"])
        con = store.connect(self.case / "datastore" / "case.db")
        try:
            names = {n for n, in con.execute("SELECT name FROM entities WHERE type='Person'")}
            self.assertIn("Jane Roe", names)
            self.assertFalse({"Oh Riverton", "Human Analyst"} & names)                    # a place or a job title read as "Last, First" never becomes a person
            rows = intake.pending(con)
            self.assertEqual([r["name"] for r in rows], ["Jane Roe"])
            self.assertEqual(rows[0]["source"], "tool-file-evidence")
            task = con.execute("SELECT id, title, status FROM actions WHERE ref='NEW-RECORDS'").fetchone()
            self.assertEqual(task[1:], ("Review 1 new record added automatically", "new"))
            from runner import run as r
            self.assertNotIn("Jane Roe", [x["n"] for x in r.entity_index(con)])          # not looked for in documents until kept
            jane = rows[0]["id"]
            self.assertEqual(intake.decide(con, [jane], "keep", "tester"), {"kept": 1, "removed": 0, "refused": []})
            self.assertIn("Jane Roe", [x["n"] for x in r.entity_index(con)])
            self.assertEqual(con.execute("SELECT status FROM actions WHERE id=?", (task[0],)).fetchone()[0], "complete")
        finally:
            con.close()

    def test_a_held_record_can_be_removed_with_its_facts_unless_something_depends_on_it(self):
        from datastore import intake, store
        con = store.connect(self.case / "datastore" / "case.db")
        try:
            before = intake.mark(con)
            a = store.add_entity(con, "Business", "Example Look-Alike Foundation"); store.add_fact(con, a, "ein", "991234567", loaded_from="connector:x")
            con.execute("INSERT INTO tag_defs(id,label) VALUES ('t-x','Example tag')"); con.execute("INSERT INTO entity_tags(entity_id,tag_id,source) VALUES (?, 't-x', 'rule')", (a,))   # a derived tag goes with it
            b = store.add_entity(con, "Business", "Example Cited Org")
            c = store.person(con, "Pat Example", state_id="TEST-ID-1")[0]                    # found by an official ID: never held
            self.assertEqual(intake.note_created(con, before, "x", ""), 2)
            con.execute("INSERT INTO actions(id,ref,kind,title,subject_entity_id,status) VALUES ('t1','T-1','follow_up','about it',?,'new')", (b,))
            rep = intake.decide(con, [a, b], "remove", "tester")
            self.assertEqual((rep["removed"], [x["name"] for x in rep["refused"]]), (1, ["Example Cited Org"]))
            self.assertIsNone(con.execute("SELECT 1 FROM entities WHERE id=?", (a,)).fetchone())
            self.assertEqual(con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (a,)).fetchone()[0], 0)
            self.assertTrue(con.execute("SELECT 1 FROM entity_edits WHERE entity_id=? AND action='delete_entity'", (a,)).fetchone())
            self.assertEqual([r["id"] for r in intake.pending(con)], [b])
            self.assertNotIn(c, intake.proposed(con))
        finally:
            con.close()

    def test_files_that_do_not_match_are_left_alone_and_names_are_made_safe(self):
        name = pipeline.accept(self.case, "../../etc/evil name?.exe", b"x")
        self.assertEqual(Path(name).parent, Path("."))
        self.assertEqual(pipeline.run_all(self.case, CONN, log=lambda m: None), [])
        self.assertTrue((self.case / "dropbox" / "inbox" / name).exists())

    def _zip(self, entries):
        import io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in entries.items():
                z.writestr(n, d)
        return buf.getvalue()

    def test_a_zip_is_unpacked_and_each_readable_file_is_filed_with_the_zip_in_its_custody(self):
        memo = b"Board memo about the budget, long enough to be read as text."
        pipeline.accept(self.case, "memo.txt", memo); pipeline.run_all(self.case, CONN, log=lambda m: None)   # one file is already filed
        data = self._zip({"SUMMARY.md": "# Share", "MANIFEST.csv": "path\n", "originals/memo.txt": memo,
                          "originals/notes.md": "# Notes on the levy vote, with enough words to read.", "originals/setup.exe": "x",
                          "originals/inner.zip": "x", "__MACOSX/._notes.md": "x"})
        pipeline.accept(self.case, "bundle.zip", data)
        res = pipeline.run_all(self.case, CONN, log=lambda m: None)
        self.assertEqual(sorted((r["file"], r["status"]) for r in res), [("memo.txt", "duplicate"), ("notes.md", "done")])
        unpacked = next(e for e in pipeline.events(self.case) if e["file"] == "bundle.zip" and e["status"] == "unpacked")
        self.assertEqual(sorted(unpacked["files"]), ["memo.txt", "notes.md"])
        self.assertEqual(sorted(s["entry"] for s in unpacked["skipped"]), ["MANIFEST.csv", "SUMMARY.md", "originals/inner.zip", "originals/setup.exe"])
        self.assertTrue((self.case / "dropbox" / "processed" / "bundle.zip").exists())                     # the zip is kept, not filed as evidence
        self.assertEqual([p.name for p in (self.case / "dropbox" / "inbox").glob("*")], [])
        ev = next(r["ev_id"] for r in res if r["file"] == "notes.md")
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            text = " ".join(r[0] for r in con.execute("SELECT content_md FROM evidence WHERE ev_id=?", (ev,))) + " ".join(
                str(r) for r in con.execute("SELECT * FROM evidence_events WHERE ev_id=?", (ev,)))
        finally:
            con.close()
        self.assertIn("unpacked from the zip bundle.zip", text)
        self.assertIn("originals/notes.md", text)

    def test_an_original_from_a_zip_is_stored_exactly_like_a_dropped_file(self):
        import hashlib
        body = b"%PDF-1.4 not parsed here; " + bytes(range(256)) * 4                        # binary content must survive unchanged
        text = "Minutes of the levy committee, long enough to be read as a text layer.".encode()
        pipeline.accept(self.case, "direct.txt", text + b" (dropped)")
        pipeline.accept(self.case, "pack.zip", self._zip({"originals/From zip.txt": text, "originals/blob.json": b'{"k": "' + body.hex().encode() + b'"}'}))
        res = {r["file"]: r for r in pipeline.run_all(self.case, CONN, log=lambda m: None)}
        con = sqlite3.connect(self.case / "datastore" / "case.db")
        try:
            def stored(ev):
                return con.execute("SELECT path, sha256, size_bytes FROM evidence_files WHERE ev_id=? AND role='original'", (ev,)).fetchall()
            direct, zipped, blob = stored(res["direct.txt"]["ev_id"]), stored(res["From zip.txt"]["ev_id"]), stored(res["blob.json"]["ev_id"])
        finally:
            con.close()
        self.assertEqual(len(zipped), 1); self.assertEqual(len(blob), 1)
        for (path, sha, size), want, name in [(zipped[0], text, "From zip.txt"), (blob[0], b'{"k": "' + body.hex().encode() + b'"}', "blob.json")]:
            self.assertEqual(Path(path).parent.name, "originals")                              # the same place a dropped file's original goes
            self.assertEqual(Path(path).parent.parent.parent, Path(direct[0][0]).parent.parent.parent)
            self.assertEqual(Path(path).name, name)                                            # the entry's own file name, not the zip's
            got = (self.case / path).read_bytes()
            self.assertEqual(got, want)                                                        # byte for byte
            self.assertEqual((sha, size), (hashlib.sha256(want).hexdigest(), len(want)))
        folder = (self.case / zipped[0][0]).parent.parent
        self.assertEqual(ingest.verify_manifest(folder), [])

    def test_unsafe_or_broken_zips_are_refused_whole(self):
        import zipfile
        for name, data, why in [("escape.zip", self._zip({"ok.txt": "fine text here", "../../evil.txt": "x"}), "outside"),
                                ("broken.zip", b"PK not really a zip", "not a readable zip")]:
            pipeline.accept(self.case, name, data)
            res = pipeline.run_all(self.case, CONN, log=lambda m: None)
            self.assertEqual([(r["file"], r["status"]) for r in res], [(name, "failed")])
            self.assertIn(why, (self.case / "dropbox" / "failed" / (name + ".error.txt")).read_text())
        self.assertEqual([p.name for p in (self.case / "dropbox" / "inbox").glob("*")], [])         # nothing from a refused zip is left behind
        old = pipeline.ZIP_MAX_FILES
        pipeline.ZIP_MAX_FILES = 2
        try:
            pipeline.accept(self.case, "many.zip", self._zip({"a.txt": "a", "b.txt": "b", "c.txt": "c"}))
            self.assertEqual(pipeline.run_all(self.case, CONN, log=lambda m: None)[0]["status"], "failed")
        finally:
            pipeline.ZIP_MAX_FILES = old

    def test_copy_from_outside_the_dropbox_is_refused(self):
        outside = self.tmp / "secret.txt"; outside.write_text("x")
        spec = {"emits": {}, "_allowed_facts": set()}
        with self.assertRaises(runner.ConnectorError):
            runner.validate(spec, {"evidence": {"title": "t", "originals": [{"filename": "a.txt", "copy_from": str(outside)}]}}, self.case)

    def test_a_page_with_only_the_state_doc_id_stamp_counts_as_a_scan(self):
        spec = importlib.util.spec_from_file_location("pdf_ocr_fetch", CONN / "tools" / "pdf-ocr" / "fetch.py")
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        self.assertLess(m.body_chars("DOC ID ----> 202005603292\n"), m.MIN_CHARS)
        self.assertGreaterEqual(m.body_chars("DOC ID ----> 202005603292\nArticles of incorporation for an example nonprofit corporation"), m.MIN_CHARS)

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
    def test_ocr_decision_per_page(self):
        spec = importlib.util.spec_from_file_location("pdf_ocr_fetch", CONN / "tools" / "pdf-ocr" / "fetch.py")
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        m.page_count = lambda p: 3
        m.layer_text = lambda p, n: ["A page with plenty of real text on it.", "", "  "][n - 1]
        m.ocr_page = lambda p, n, dpi, tmp: "scanned words"
        pdf = self.tmp / "x.pdf"; pdf.write_bytes(b"%PDF")
        pages, methods, warn = m.extract(pdf, have_ocr=True)
        self.assertEqual((methods, pages[1], warn), (["text", "ocr", "ocr"], "scanned words", []))
        pages, methods, warn = m.extract(pdf, have_ocr=False)
        self.assertEqual(methods, ["text", "unread", "unread"]); self.assertIn("2 scanned page(s)", warn[0])

if __name__ == "__main__":
    unittest.main()


class PipelineApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import http.client, threading
        from ui import server
        cls.http = http.client
        cls.tmp = Path(tempfile.mkdtemp()); cls.case = cls.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", cls.case)
        ingest.build(cls.case, cls.case / "datastore" / "case.db")
        cls.srv = server.make_server(cls.case, host="127.0.0.1", port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); shutil.rmtree(cls.tmp)

    def call(self, method, path, body=None, headers=None):
        c = self.http.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if isinstance(body, dict):
            body, h["Content-Type"] = json.dumps(body), "application/json"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse(); d = json.loads(r.read() or b"{}"); c.close()
        return r.status, d

    @unittest.skipUnless(shutil.which("pdftotext"), "poppler is not installed")
    def test_upload_processes_in_the_background_and_the_flow_pictures_are_generated(self):
        s, d = self.call("POST", "/api/dropbox?name=Memo.pdf", tiny_pdf("Example memo with enough text to be read"), {"Content-Type": "application/pdf", "X-Filename": "Memo.pdf"})
        self.assertEqual((s, d["stored"]), (200, "Memo.pdf"))
        import time
        for _ in range(60):
            s, st = self.call("GET", "/api/dropbox")
            if s == 200 and st["counts"]["processed"] == 1:         # a poll that lands mid-move can fail once; keep polling
                break
            time.sleep(0.25)
        self.assertEqual(s, 200, st)
        self.assertEqual((st["counts"]["processed"], st["counts"]["inbox"]), (1, 0))
        self.assertEqual([p["name"] for p in st["pipelines"]], ["pdf-dropbox"])
        self.assertEqual([x["kind"] for x in st["pipelines"][0]["stages"]], ["transform", "transform", "transform", "transform", "source"])
        self.assertTrue(any(e["status"] == "done" and e["stage"] == "*" for e in st["events"]))
        s, flows = self.call("GET", "/api/workflows")
        pipe = next(f for f in flows if f["kind"] == "pipeline")
        self.assertEqual([x["type"] for x in pipe["steps"]], ["dropbox", "transform", "transform", "transform", "transform", "connector", "evidence"])
        self.assertEqual(pipe["last_status"], "done")

    def test_uploads_of_other_kinds_or_empty_files_are_refused(self):
        self.assertEqual(self.call("POST", "/api/dropbox?name=run.exe", b"MZ", {"Content-Type": "application/octet-stream"})[0], 400)
        self.assertEqual(self.call("POST", "/api/dropbox?name=empty.pdf", b"", {"Content-Type": "application/pdf"})[0], 400)

class ZipUploadApi(unittest.TestCase):
    """Its own server and case, so the files it uploads cannot change the counts PipelineApi checks."""
    setUpClass = classmethod(PipelineApi.setUpClass.__func__)
    tearDownClass = classmethod(PipelineApi.tearDownClass.__func__)
    call = PipelineApi.call

    def test_a_zip_upload_is_accepted(self):
        import io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Note.txt", "A short note about the board meeting, long enough to read.")
        s, d = self.call("POST", "/api/dropbox?name=Notes.zip", buf.getvalue(), {"Content-Type": "application/zip", "X-Filename": "Notes.zip"})
        self.assertEqual((s, d.get("stored")), (200, "Notes.zip"))

    def test_an_email_upload_with_the_type_the_browser_gives_is_accepted(self):
        data = b"From: orla@example.org\nTo: bram@example.org\nSubject: Complaint\n\nA complaint about the Riverton board, long enough to read.\n"
        for name, ctype in (("Complaint.eml", "message/rfc822"), ("Packet.msg", "application/vnd.ms-outlook")):
            s, d = self.call("POST", "/api/dropbox?name=" + name, data if name.endswith(".eml") else __import__("msgbuild").build(subject="Packet"), {"Content-Type": ctype, "X-Filename": name})
            self.assertEqual((s, d.get("stored")), (200, name))
        self.assertEqual(self.call("POST", "/api/dropbox?name=Complaint.eml", b"{}", {"Content-Type": "application/json"})[0], 400)   # JSON is still a JSON request
