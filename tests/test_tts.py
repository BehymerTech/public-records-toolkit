import json, os, shutil, subprocess, sys, tempfile, unittest, wave
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import tts

FAKE = '''
import numpy as np
class Kokoro:
    def __init__(self, model, voices):
        open(model).close(); open(voices).close()
    def get_voices(self):
        return ["af_heart", "bm_george", "af_sarah", "af_nicole", "bf_isabella"]
    def get_voice_style(self, name):
        return np.full((510, 1, 256), 0.1, dtype="float32")
    def create(self, text, voice, speed, lang):
        if "BOOM" in text: raise RuntimeError("bad text")
        if not isinstance(voice, str): assert voice.dtype == np.float32 and voice.shape == (510, 1, 256)
        n = int(24000 * 0.1 * max(1, len(text) // 10) / speed)
        return (0.2 * np.sin(np.arange(n) / 10.0)).astype("float32"), 24000
'''

FAKE_ORT = '''
class SessionOptions: pass
class GraphOptimizationLevel: ORT_ENABLE_ALL = 99
def InferenceSession(*a, **k): raise RuntimeError("fake onnxruntime: the worker falls back to Kokoro(model, voices)")
'''

class Text(unittest.TestCase):
    def test_text_is_written_the_way_it_is_said(self):
        t = tts.prepare_text("## What was checked\n- **EV-0514** shows [the page](https://x.test/a) on 2026-12-18.\n- Cost: $812,494.19 (24.0%), see DOC-EV-0468 & Dr. Twinley, Nov. 14, 2023.")
        self.assertIn("What was checked.", t)
        self.assertIn("evidence 514 shows the page on December 18, twenty twenty-six.", t)
        self.assertIn("812,494 dollars and 19 cents (24.0 percent)", t)
        self.assertIn("the review of evidence 468 and Doctor Twinley, November 14, twenty twenty-three", t)
        self.assertNotIn("*", t); self.assertNotIn("https", t)
        self.assertIn("AI narrative, written December 18, twenty twenty-six.", tts.prepare_text("[AI narrative 2026-12-18]\nText."))
        self.assertEqual(tts.prepare_text("$2M and $1 and 2014-2017"), "2 million dollars and 1 dollar and twenty fourteen to twenty seventeen")

    def test_years_and_addresses_are_read_as_people_say_them(self):
        say = tts.prepare_text
        self.assertEqual(say("1986, 1905, 1900, 2000, 2009, 2010, the 1990s."), "nineteen eighty-six, nineteen oh five, nineteen hundred, two thousand, two thousand nine, twenty ten, the nineteen nineties.")
        self.assertEqual(say("$2,024 and 4,000 and 1,500"), "2,024 dollars and 4,000 and 1,500")                       # amounts and counts are not years
        self.assertEqual(say("Lives at 12 Dunmorrow Dr, Riverton, OH 45402. Dr. Quennell and Dr Varga."),
                         "Lives at 12 Dunmorrow Drive, Riverton, Ohio, 4 5 4 0 2. Doctor Quennell and Doctor Varga.")
        self.assertEqual(say("136 S. Ashdown St., Apt 7; St. Orla's Church; 9 W Twinley Ave"),
                         "136 South Ashdown Street, apartment 7; Saint Orla's Church; 9 West Twinley Avenue")
        self.assertEqual(say("Near 9 W Twinley Ave. The next one."), "Near 9 West Twinley Avenue. The next one.")
        self.assertEqual(say("Near 1 Orla St. and 2 Bram Rd., then home"), "Near 1 Orla Street and 2 Bram Road, then home")
        self.assertEqual(say("ADA QUENNELL 12 LAKE RD STE 4 LAKEPORT OH 43614-0001"), "ADA QUENNELL 12 LAKE Road suite 4 LAKEPORT Ohio, 4 3 6 1 4, 0 0 0 1")

    def test_long_text_is_split_at_sentences(self):
        text = " ".join(f"Sentence number {i} is here." for i in range(60)) + "\n\nA new paragraph."
        parts = tts.split_parts(text, 120)
        self.assertGreater(len(parts), 5)
        self.assertTrue(all(len(p) <= 240 for p in parts))
        self.assertTrue(all(p.endswith(".") for p in parts))
        self.assertEqual(" ".join(parts).split(), text.split())
        self.assertTrue(all(len(p) <= 240 for p in tts.split_parts("a, " * 400, 120)))
        quick = tts.split_parts(text, 400, 60)
        self.assertEqual([len(p) <= c for p, c in zip(quick, (60, 120, 240, 400, 400))], [True] * 5)  # a short first part, then each about twice the last
        self.assertGreater(len(quick[2]), 150)
        long_first = tts.split_parts("DPS superintendent (interim July 2023; permanent February 2024); cleared by the summary of August 14, 2026. Next.", 400, 80)
        self.assertEqual(long_first[0], "DPS superintendent (interim July 2023; permanent February 2024);")          # no sentence end at all: cut at commas

class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "lib").mkdir(); (self.tmp / "lib" / "kokoro_onnx.py").write_text(FAKE)
        (self.tmp / "lib" / "onnxruntime.py").write_text(FAKE_ORT)               # the tests need numpy only, not the real engine
        models = self.tmp / "models"; models.mkdir()
        (models / tts.MODEL_FILES["standard"]).write_bytes(b"x" * 1_000_001); (models / tts.VOICES_FILE).write_bytes(b"v")
        self.old = (tts.MODELS, os.environ.get("PYTHONPATH"), os.environ.get("PRT_TTS_PYTHON"))
        tts.MODELS = models; os.environ["PYTHONPATH"] = str(self.tmp / "lib"); os.environ["PRT_TTS_PYTHON"] = sys.executable
        tts.WORKER_PROC.stop(); tts._status["value"] = None
        self.case = self.tmp / "case"; self.case.mkdir()

    def tearDown(self):
        tts.WORKER_PROC.stop(); tts._status["value"] = None
        tts.MODELS = self.old[0]
        for k, v in (("PYTHONPATH", self.old[1]), ("PRT_TTS_PYTHON", self.old[2])):
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_parts_are_made_once_cached_and_errors_are_reported(self):
        st = tts.status(fresh=True)
        self.assertTrue(st["ready"], st["problem"])
        parts = tts.plan(self.case, "First sentence here. " * 40, "bm_george", 1.1)
        self.assertGreater(len(parts), 1)
        a = tts.audio(self.case, parts[0]["id"])
        self.assertIn(a.suffix, (".ogg", ".wav"))
        if a.suffix == ".wav":
            with wave.open(str(a)) as w:
                self.assertEqual((w.getframerate(), w.getnchannels()), (24000, 1))
        mtime = a.stat().st_mtime_ns
        self.assertEqual(tts.audio(self.case, parts[0]["id"]), a)                     # cached: not made again
        self.assertEqual(a.stat().st_mtime_ns >= mtime, True)
        with self.assertRaises(tts.TTSError): tts.audio(self.case, tts.plan(self.case, "BOOM.")[0]["id"])
        with self.assertRaises(tts.TTSError): tts.audio(self.case, tts.plan(self.case, "Hello there.", "am_nobody")[0]["id"])
        tts.WORKER_PROC.proc.kill(); tts.WORKER_PROC.proc.wait()                         # a worker that died is started again
        self.assertTrue(tts.audio(self.case, tts.plan(self.case, "Again, please.")[0]["id"]).exists())
        with self.assertRaises(LookupError): tts.audio(self.case, "0" * 32)
        with self.assertRaises(ValueError): tts.plan(self.case, "x" * (tts.MAX_TEXT + 1))
        with self.assertRaises(ValueError): tts.plan(self.case, "Hi.", "../../etc")
        with self.assertRaises(ValueError): tts.plan(self.case, "Hi.", speed=9)

    def test_a_preset_blends_voices_and_opens_with_a_chirp(self):
        import shutil as sh
        parts = tts.plan(self.case, "First sentence here. " * 30, "x_computer", 1.0)
        specs = [json.loads((tts.cache_dir(self.case) / f"{p['id']}.json").read_text()) for p in parts]
        self.assertEqual([s["chirp"] for s in specs], [True] + [False] * (len(specs) - 1))
        a = tts.audio(self.case, parts[0]["id"]); b = tts.audio(self.case, parts[1]["id"])
        self.assertTrue(a.exists() and b.exists())
        self.assertNotEqual(parts[0]["id"], tts.plan(self.case, "First sentence here. " * 30, "af_sarah", 1.0)[0]["id"])
        self.assertIn("x_computer", [v["id"] for v in tts.status(fresh=True)["voices"]])
        if sh.which("ffprobe"):
            dur = lambda p: float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout)
            plain = tts.audio(self.case, tts.plan(self.case, "First sentence here. " * 30, "af_heart", 1.0 / tts.PRESETS["x_computer"]["speed"])[0]["id"])
            self.assertGreater(dur(a), dur(plain) + 0.3)                                     # the chirp and its pause come first

    def test_warming_starts_the_worker_in_the_background(self):
        import time
        tts.status(fresh=True); tts.warm()
        for _ in range(50):
            if tts.WORKER_PROC.proc is not None and not tts.WORKER_PROC.lock.locked(): break
            time.sleep(0.1)
        self.assertIsNotNone(tts.WORKER_PROC.proc); self.assertIsNone(tts.WORKER_PROC.proc.poll())

    def test_the_cache_keeps_the_most_recently_played(self):
        d = tts.cache_dir(self.case)
        for i in range(5):
            p = d / f"{i:032x}.wav"; p.write_bytes(b"x" * 400_000); os.utime(p, (i, i))
        tts._trim(d, limit=1)
        self.assertEqual(sorted(p.name for p in d.glob("*.wav")), [f"{3:032x}.wav", f"{4:032x}.wav"])
        self.assertEqual(len(list(d.glob("*.wav"))), 2)

    def test_not_set_up_says_what_to_do(self):
        tts.MODELS = self.tmp / "none"; tts._status["value"] = None
        st = tts.status(fresh=True)
        self.assertFalse(st["ready"]); self.assertIn("Set up read-aloud", st["problem"])

if __name__ == "__main__":
    unittest.main()
