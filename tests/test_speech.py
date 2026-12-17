"""Speech to text, with a stand-in faster_whisper package (the real model is large and slow): the worker, the text step and the job are the real code."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, speech, store
from runner import run as runner

FAKE = '''
__version__ = "0.0-test"
class _S:
    def __init__(self, a, b, t): self.start, self.end, self.text = a, b, t
class WhisperModel:
    def __init__(self, *a, **k): pass
    def transcribe(self, audio, **k):
        secs = len(audio) / 16000
        return iter([_S(0.5, 2.0, " Good evening, the meeting is called to order."), _S(65.0, 70.0, " Motion by Orla Quennell.")][: 2 if secs > 1 else 0]), None
'''

@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
class Speech(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        pkg = self.tmp / "fake" / "faster_whisper"; pkg.mkdir(parents=True); (pkg / "__init__.py").write_text(FAKE)
        self.env = {k: os.environ.get(k) for k in ("PYTHONPATH", "PRT_STT_PYTHON")}
        os.environ["PYTHONPATH"] = str(self.tmp / "fake"); os.environ["PRT_STT_PYTHON"] = sys.executable
        self.addCleanup(self.restore)
        self.wav = self.tmp / "meeting.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(self.wav)], check=True)

    def restore(self):
        for k, v in self.env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_transcript_text(self):
        r = speech.transcribe(self.wav)
        self.assertEqual((r["duration"], r["engine"], len(r["segments"])), (3.0, "faster-whisper 0.0-test", 2))
        t = speech.as_text(r, "meeting.wav")
        self.assertIn("Machine transcript of meeting.wav (0:00:03 long)", t)
        self.assertIn("[0:01:05] Motion by Orla Quennell.", t)
        self.assertTrue(speech.is_media("A.MP4")); self.assertFalse(speech.is_media("a.pdf"))

    def test_text_step_and_existing_job(self):
        work = self.tmp / "work"
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "pdf-ocr", input=json.dumps({"file": str(self.wav), "work_dir": str(work)}),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["transcribed"], 1)
        self.assertIn("called to order", (work / "text" / "meeting.txt").read_text())
        case = self.tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        con = store.connect(case / "datastore" / "case.db")
        folder = con.execute("SELECT folder FROM evidence ORDER BY ev_id LIMIT 1").fetchone()[0]; ev = con.execute("SELECT ev_id FROM evidence ORDER BY ev_id LIMIT 1").fetchone()[0]
        con.close()
        (case / folder / "originals").mkdir(parents=True, exist_ok=True)
        shutil.copy(self.wav, case / folder / "originals" / "council-meeting.wav")
        job = ROOT / "connectors" / "tools" / "transcribe-existing"
        out = runner.run_job(job, case, {})
        self.assertEqual(len(out["transcribed"]), 1, out)
        con = store.connect(case / "datastore" / "case.db")
        t = con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND path LIKE '%council-meeting-transcript.txt'", (ev,)).fetchone()
        self.assertIn("Motion by Orla Quennell", t[0])
        if (case / folder / "manifest.csv").exists():                               # an older item: custody and manifest are files beside it
            self.assertIn("council-meeting-transcript.txt", (case / folder / "chain-of-custody.md").read_text())
            self.assertIn("text/council-meeting-transcript.txt", (case / folder / "manifest.csv").read_text())
        else:
            self.assertTrue(con.execute("SELECT 1 FROM evidence_events WHERE ev_id=? AND action='text-added' AND detail LIKE '%tool-transcribe-existing%'", (ev,)).fetchone())
        con.close()
        self.assertEqual(runner.run_job(job, case, {})["transcribed"], [])           # nothing left to do

if __name__ == "__main__":
    unittest.main()
