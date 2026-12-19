"""Recordings are titled with what they are, when they were made and their length (datastore/mediainfo.py), in the dropbox and afterwards."""
import shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, mediainfo, store
from runner import run as runner

FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def make_audio(path, seconds=3, created="", offset=""):
    meta = (["-metadata", f"creation_time={created}"] if created else []) + (["-metadata", f"com.samsung.android.utc_offset={offset}"] if offset else [])
    subprocess.run(["ffmpeg", "-v", "quiet", "-y", "-f", "lavfi", "-i", f"anullsrc=r=16000:cl=mono", "-t", str(seconds), "-c:a", "aac",
                    "-movflags", "use_metadata_tags", *meta, str(path)], check=True)


class Names(unittest.TestCase):
    def test_times_recorders_write_in_file_names(self):
        self.assertEqual(str(mediainfo.from_name("Voice 260311_072805")), "2026-03-11 07:28:05")
        self.assertEqual(str(mediainfo.from_name("REC_20251102-181500")), "2025-11-02 18:15:00")
        self.assertEqual(str(mediainfo.from_name("Recording 2026-01-05 09.04.33")), "2026-01-05 09:04:33")
        self.assertIsNone(mediainfo.from_name("Board meeting audio"))
        self.assertIsNone(mediainfo.from_name("Track 991399_999999"))                     # not a real date


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class Recordings(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_title_has_start_from_the_name_length_and_a_metadata_check(self):
        f = self.tmp / "Voice 260311_072805 _2_.m4a"                                      # a renamed copy: the _2_ is dropped from the title
        make_audio(f, 3, created="2026-03-11T11:28:08Z", offset="-0400")
        d = mediainfo.describe(f)
        self.assertEqual(d["title"], "Audio recording, March 11, 2026, 7:28 a.m. (0:03): Voice 260311_072805")
        self.assertIn("UTC-04:00", d["lines"][0]); self.assertIn("agrees", d["lines"][0])
        make_audio(f, 3, created="2026-03-11T15:00:00Z", offset="-0400")
        self.assertIn("check which is right", mediainfo.describe(f)["lines"][0])

    def test_without_a_time_in_the_name_the_metadata_time_is_given_as_when_the_file_was_written(self):
        f = self.tmp / "interview.m4a"
        make_audio(f, 2, created="2026-02-01T18:30:00Z")
        d = mediainfo.describe(f)
        self.assertEqual(d["title"], "Audio recording, Feb. 1, 2026, 6:30 p.m. (0:02): interview")
        self.assertIn("file written", d["lines"][0])

    def test_dropbox_evidence_step_titles_a_recording_and_an_old_item_can_be_retitled(self):
        case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        (case / "dropbox" / "inbox").mkdir(parents=True)
        f = case / "dropbox" / "inbox" / "Voice 260311_072805.m4a"
        make_audio(f, 3, created="2026-03-11T11:28:08Z", offset="-0400")
        work = self.tmp / "work"; (work / "text").mkdir(parents=True)
        (work / "text" / "Voice 260311_072805.txt").write_text("Machine transcript.\n\n[0:00:01] Good morning.\n")
        out = runner.run(ROOT / "connectors" / "tools" / "file-evidence", case, {"file": str(f), "work_dir": str(work), "provided_by": "pulled from Nextcloud"})
        con = sqlite3.connect(case / "datastore" / "case.db")
        title, typ, md = con.execute("SELECT title, type, content_md FROM evidence WHERE ev_id=?", (out["ev_id"],)).fetchone()
        self.assertEqual((title, typ), ("Audio recording, March 11, 2026, 7:28 a.m. (0:03): Voice 260311_072805", "recording"))
        self.assertIn("**Recording:** 0:03 long; started March 11, 2026", md)
        con.execute("UPDATE evidence SET title='Nextcloud folder Dropbox', content_md=? WHERE ev_id=?", ("# Nextcloud folder Dropbox\n" + md.partition("\n")[2].replace("**Recording:**", "Recording:"), out["ev_id"]))
        con.commit(); con.close()
        con = store.connect(case / "datastore" / "case.db")
        self.assertEqual(mediainfo.retitle(con, case, out["ev_id"]), title)
        con.commit()
        md2 = con.execute("SELECT content_md FROM evidence WHERE ev_id=?", (out["ev_id"],)).fetchone()[0]
        self.assertTrue(md2.startswith(f"# {title}\nEarlier title: Nextcloud folder Dropbox\n"))
        self.assertEqual(con.execute("SELECT action FROM evidence_events WHERE ev_id=? ORDER BY at DESC LIMIT 1", (out["ev_id"],)).fetchone()[0], "retitled")
        self.assertEqual(mediainfo.retitle(con, case, out["ev_id"]), "")                  # already right: nothing to do
        con.close()


if __name__ == "__main__":
    unittest.main()
