"""Audio and video evidence plays in the page, from a given moment, beside its transcript: the server streams media files and honours a browser's Range request, so a player can seek."""
import json, shutil, socket, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, store
from ui.responses import byte_range

SAID = "9b0a1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d"

class Ranges(unittest.TestCase):
    def test_single_ranges_are_read_and_others_send_the_whole_file(self):
        self.assertEqual(byte_range("bytes=0-99", 1000), (0, 99))
        self.assertEqual(byte_range("bytes=900-", 1000), (900, 999))
        self.assertEqual(byte_range("bytes=950-5000", 1000), (950, 999))       # an end past the file stops at the last byte
        self.assertEqual(byte_range("bytes=-100", 1000), (900, 999))           # the last 100 bytes
        self.assertEqual(byte_range("bytes=-5000", 1000), (0, 999))
        self.assertIsNone(byte_range(None, 1000))
        self.assertIsNone(byte_range("bytes=0-1,5-6", 1000))                   # several ranges: the whole file
        self.assertIsNone(byte_range("items=0-1", 1000))
        self.assertEqual(byte_range("bytes=1000-", 1000), "bad")
        self.assertEqual(byte_range("bytes=50-10", 1000), "bad")
        self.assertEqual(byte_range("bytes=-0", 1000), "bad")

class Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.case = cls.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", cls.case)
        ingest.build(cls.case, cls.case / "datastore" / "case.db")
        con = store.connect(cls.case / "datastore" / "case.db")
        cls.ev, folder = con.execute("SELECT ev_id, folder FROM evidence ORDER BY ev_id LIMIT 1").fetchone()
        cls.fid = "0e1d2c3b-4a59-4687-9a1b-2c3d4e5f6a7b"
        cls.data = bytes(range(256)) * 400                                     # 102,400 bytes standing in for a recording (the server never decodes it)
        rel = f"{folder}/originals/Voice 260311_072805.m4a"
        (cls.case / rel).parent.mkdir(parents=True, exist_ok=True)
        (cls.case / rel).write_bytes(cls.data)
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes) VALUES (?,?,?,'original','.m4a',?)", (cls.fid, cls.ev, rel, len(cls.data)))
        cls.rel = rel
        lines = "".join(f"[{i // 3600}:{i // 60 % 60:02d}:{i % 60:02d}] passage number {i} of the meeting\n" for i in range(0, 14400, 2))       # four hours: longer than the usual text limit
        cls.said = lines.replace("[1:05:12] passage", "[1:05:12] zanzibar motion, passage")
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('9b0a1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d',?,?,'text',?)", (cls.ev, "text/Voice 260311_072805.txt", "Machine transcript of a recording.\n\n" + cls.said))
        con.execute("INSERT INTO evidence_files(id,ev_id,path,role,text_md) VALUES ('plain1',?,'text/letter.txt','text','A letter about the zanzibar matter, sent [1:05] in the afternoon.')", (cls.ev,))
        store.rebuild_search(con)
        con.commit(); con.close()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); cls.port = s.getsockname()[1]; s.close()
        cls.proc = subprocess.Popen([sys.executable, "-m", "ui.server", "--case", str(cls.case), "--host", "127.0.0.1", "--port", str(cls.port), "--no-scheduler"],
                                    cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**__import__("os").environ, "PRT_OFFLINE": "1"})
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close(); break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(10); shutil.rmtree(cls.tmp, ignore_errors=True)

    def get(self, path, rng=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"Range": rng} if rng else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_evidence_audio_streams_whole_and_in_ranges(self):
        url = f"/api/evidence/{self.ev}/files/{self.fid}/raw"
        st, hd, body = self.get(url)
        self.assertEqual((st, body), (200, self.data))
        self.assertEqual(hd["Content-Type"], "audio/mp4")
        self.assertEqual(hd["Accept-Ranges"], "bytes")
        self.assertTrue(hd["Content-Disposition"].startswith("inline"))
        st, hd, body = self.get(url, "bytes=1000-1999")
        self.assertEqual(st, 206)
        self.assertEqual(body, self.data[1000:2000])
        self.assertEqual(hd["Content-Range"], f"bytes 1000-1999/{len(self.data)}")
        st, hd, body = self.get(url, "bytes=-10")
        self.assertEqual((st, body), (206, self.data[-10:]))
        st, hd, body = self.get(url, f"bytes={len(self.data)}-")
        self.assertEqual(st, 416)
        self.assertEqual(hd["Content-Range"], f"bytes */{len(self.data)}")

    def test_the_file_browser_streams_media_too(self):
        from urllib.parse import quote
        st, hd, body = self.get("/api/files/raw?path=" + quote(self.rel), "bytes=0-9")
        self.assertEqual((st, body), (206, self.data[:10]))
        self.assertEqual(hd["Content-Type"], "audio/mp4")

    def test_a_transcript_is_marked_as_timed_and_served_whole(self):
        files = {f["id"]: f for f in json.loads(self.get(f"/api/evidence/{self.ev}")[2])["files"]}
        self.assertEqual((files[SAID]["timed"], files["plain1"]["timed"], files[self.fid]["timed"]), (True, False, False))
        self.assertNotIn("head", files[SAID])
        d = json.loads(self.get(f"/api/evidence/{self.ev}/files/{SAID}/text")[2])
        self.assertGreater(d["chars"], 200 * 1024); self.assertFalse(d["truncated"]); self.assertTrue(d["text"].endswith(self.said))

    def test_a_search_hit_in_a_transcript_gives_its_time(self):
        rows = {r["file"]: r for r in json.loads(self.get("/api/search?q=zanzibar")[2])["rows"]}
        self.assertEqual((rows[SAID]["at"], rows["plain1"]["at"]), ("1:05:12", ""))
        self.assertNotIn("row", rows[SAID])

    def test_the_page_offers_a_player_for_audio_and_video(self):
        js = (ROOT / "ui" / "static" / "preview.js").read_text()
        for e in ("m4a", "mp3", "wav", "mp4", "mov", "webm"):
            self.assertRegex(js, rf'\b{e}: "(audio|video)"')
        self.assertIn("recordings(api, id, d.files, e.source_location)", (ROOT / "ui" / "static" / "pages" / "evidence.js").read_text())

if __name__ == "__main__":
    unittest.main()
