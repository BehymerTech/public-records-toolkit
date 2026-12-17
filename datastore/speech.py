"""Speech to text for audio and video evidence: meeting recordings, interviews, voicemails, videos saved from a page. Runs on this machine with
faster-whisper (an open speech-recognition model); nothing is sent anywhere and no AI reads the recording. The same file and model give the same
transcript. Standard library here; the engine runs in tools/stt_worker.py under the Python that has faster-whisper:

    PRT_STT_PYTHON                                   a Python with faster-whisper installed, if set
    ~/.local/share/public-records-toolkit/stt/bin/python   the toolkit's own environment (see the README, "Transcribing audio and video")
    this Python                                      when faster-whisper is installed in it

The model (PRT_STT_MODEL, default small.en, about 0.5 GB) is downloaded from Hugging Face the first time it is used and kept in the usual cache.
A transcript is machine output: names in particular can be misheard. Check the recording before quoting it."""
import json, os, shutil, subprocess, sys
from pathlib import Path

MEDIA = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".flac", ".aac", ".wma", ".amr", ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg", ".3gp"}
MODEL = os.environ.get("PRT_STT_MODEL", "small.en")
WORKER = Path(__file__).resolve().parents[1] / "tools" / "stt_worker.py"
VENV = Path.home() / ".local" / "share" / "public-records-toolkit" / "stt" / "bin" / "python"

class SpeechError(RuntimeError):
    pass

def is_media(name):
    return Path(str(name)).suffix.lower() in MEDIA

def engine():
    """The Python that can run the worker, or '' when faster-whisper is not installed anywhere it looks."""
    for py in filter(None, [os.environ.get("PRT_STT_PYTHON"), str(VENV) if VENV.exists() else "", sys.executable]):
        try:
            if subprocess.run([py, "-c", "import faster_whisper"], capture_output=True, timeout=60).returncode == 0:
                return py
        except (OSError, subprocess.TimeoutExpired):
            continue
    return ""

def available():
    return bool(engine() and shutil.which("ffmpeg"))

def stamp(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"

def transcribe(path, model=None, threads=None, timeout=7200):
    """{"segments": [[start, end, text]], "duration", "model", "engine"} for an audio or video file. Raises SpeechError with a plain message."""
    if not shutil.which("ffmpeg"):
        raise SpeechError("ffmpeg is not installed, so the audio cannot be read")
    py = engine()
    if not py:
        raise SpeechError("speech-to-text is not installed (faster-whisper): see the README, Transcribing audio and video")
    threads = threads or max(1, min((os.cpu_count() or 4) - 2, 8))
    try:
        p = subprocess.run([py, str(WORKER), str(path), model or MODEL, str(threads)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SpeechError(f"transcription took longer than {timeout // 60} minutes and was stopped")
    if p.returncode != 0:
        raise SpeechError((p.stderr.strip().splitlines() or ["the transcriber failed"])[-1][:300])
    return json.loads(p.stdout)

def as_text(result, source_name=""):
    """The transcript as plain text: a header saying what it is, then one line per segment with its time in the recording."""
    head = (f"Machine transcript of {source_name or 'the recording'} ({stamp(result.get('duration') or 0)} long), made on this machine by "
            f"{result.get('engine', 'faster-whisper')} with the {result.get('model', MODEL)} model. Not checked by a person: names and numbers can be misheard. "
            "Times are hours:minutes:seconds into the recording.")
    lines = [f"[{stamp(s)}] {t}" for s, _, t in result.get("segments") or []]
    return head + "\n\n" + ("\n".join(lines) if lines else "(no speech found)") + "\n"
