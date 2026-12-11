import http.client, io, json, shutil, sqlite3, sys, tempfile, threading, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store
from ui import server

class EvidenceInDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.case = self.tmp / "case"; (self.case / "datastore").mkdir(parents=True)
        self.con = store.connect(self.case / "datastore" / "case.db"); self.con.row_factory = sqlite3.Row; self.addCleanup(self.con.close)
        self.folder = self.case / "evidence" / "items" / "EV-0001-memo"
        (self.folder / "originals").mkdir(parents=True)
        (self.folder / "originals" / "memo.txt").write_text("the original memo")
        ingest.record_evidence(self.con, self.case, "EV-0001", self.folder,
                               {"slug": "memo", "type": "document", "tier": "T2", "source_location": "https://example.org/memo", "collected": "2026-12-11", "sha256": ingest.sha256(self.folder / "originals" / "memo.txt")},
                               "# Memo\n\nSummary text.\n", [{"filename": "memo.txt", "text": "the original memo"}], ["memo.txt"], connector="tool-test", inputs={"a": 1})
        self.con.commit()

    def test_only_the_original_is_on_disk_and_the_record_is_in_the_database(self):
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["originals"])
        e = self.con.execute("SELECT title, tier, source_location, content_md FROM evidence WHERE ev_id='EV-0001'").fetchone()
        self.assertEqual((e["title"], e["tier"], e["source_location"]), ("Memo", "T2", "https://example.org/memo")); self.assertIn("Summary text", e["content_md"])
        roles = sorted(r[0] for r in self.con.execute("SELECT role FROM evidence_files WHERE ev_id='EV-0001'"))
        self.assertEqual(roles, ["content", "original", "text"])
        ev = self.con.execute("SELECT action, detail FROM evidence_events WHERE ev_id='EV-0001'").fetchall()
        self.assertEqual(ev[0]["action"], "collected"); self.assertEqual(json.loads(ev[0]["detail"])["connector"], "tool-test")

    def test_verify_catches_a_changed_original_and_an_unrecorded_file(self):
        self.assertEqual(ingest.verify_item(self.con, self.case, "EV-0001"), [])
        self.assertEqual(ingest.verify_manifest(self.folder), [])                       # the folder-only entry point finds the database by itself
        (self.folder / "originals" / "memo.txt").write_text("tampered")
        self.assertEqual(ingest.verify_item(self.con, self.case, "EV-0001"), ["evidence/items/EV-0001-memo/originals/memo.txt: hash mismatch"])
        (self.folder / "originals" / "memo.txt").write_text("the original memo"); (self.folder / "originals" / "extra.txt").write_text("x")
        self.assertEqual(ingest.verify_item(self.con, self.case, "EV-0001"), ["originals/extra.txt: not recorded"])

    def test_rebuilding_does_not_wipe_the_database_record(self):
        ingest.ingest_evidence(self.con, self.case)
        self.assertIn("Summary text", self.con.execute("SELECT content_md FROM evidence WHERE ev_id='EV-0001'").fetchone()[0])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM evidence_files WHERE ev_id='EV-0001'").fetchone()[0], 3)

    def test_added_text_is_logged_and_searchable(self):
        ingest.add_text(self.con, self.case, "EV-0001", "memo-ocr.txt", "unique ocrphrase here", tool="tool-ocr-existing")
        self.con.commit(); store.rebuild_search(self.con)
        self.assertEqual([r["action"] for r in self.con.execute("SELECT action FROM evidence_events WHERE ev_id='EV-0001' ORDER BY at, rowid")], ["collected", "text-added"])
        self.assertTrue(self.con.execute("SELECT 1 FROM evidence_files WHERE ev_id='EV-0001' AND text_md LIKE '%ocrphrase%'").fetchone())

    def test_the_bundle_has_the_generated_custody_files(self):
        data, name = ingest.export_bundle(self.con, self.case, "EV-0001")
        z = zipfile.ZipFile(io.BytesIO(data)); names = z.namelist()
        self.assertEqual(name, "EV-0001-memo-custody.zip")
        for want in ("originals/memo.txt", "content.md", "text/memo.txt", "source.json", "manifest.csv", "chain-of-custody.md"):
            self.assertIn(f"EV-0001-memo/{want}", names)
        self.assertIn("collected", z.read("EV-0001-memo/chain-of-custody.md").decode())
        self.assertIn("originals/memo.txt,", z.read("EV-0001-memo/manifest.csv").decode())
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["originals"])      # still nothing extra on disk

class Api(EvidenceInDatabase):
    def test_virtual_files_are_served_from_the_database_and_the_bundle_downloads(self):
        srv = server.make_server(self.case, host="127.0.0.1", port=0); self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start(); self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=15); c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
            r = c.getresponse(); b = r.read(); c.close(); return r.status, b
        s, b = get("/api/evidence/EV-0001"); d = json.loads(b)
        self.assertEqual([c["action"] for c in d["custody"]], ["collected"])
        txt = next(f for f in d["files"] if f["role"] == "text")
        s, b = get(f"/api/evidence/EV-0001/files/{txt['id']}/raw")
        self.assertEqual((s, b), (200, b"the original memo"))
        s, b = get("/api/evidence/EV-0001/bundle")
        self.assertEqual(s, 200); self.assertTrue(zipfile.is_zipfile(io.BytesIO(b)))
        self.assertEqual(get("/api/evidence/EV-0999/bundle")[0], 404)

if __name__ == "__main__":
    unittest.main()


class Cli(EvidenceInDatabase):
    def test_verify_and_export(self):
        import subprocess
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "tools" / "evidence_tools.py"), *a], capture_output=True, text=True)
        self.con.commit()
        r = run("verify", str(self.case)); self.assertEqual((r.returncode, r.stdout.strip()), (0, "all items match"))
        out = self.tmp / "b.zip"
        self.assertEqual(run("export", str(self.case), "EV-0001", str(out)).returncode, 0); self.assertTrue(zipfile.is_zipfile(out))
        (self.folder / "originals" / "memo.txt").write_text("changed")
        r = run("verify", str(self.case)); self.assertEqual(r.returncode, 1); self.assertIn("hash mismatch", r.stdout)
