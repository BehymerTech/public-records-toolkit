"""Read aloud: text to speech on this machine, CPU only, with Kokoro (an open 82M-parameter voice model, Apache-2.0) run by ONNX Runtime. Nothing is
sent anywhere. Standard library here; the engine runs in tools/tts_worker.py under the Python that has kokoro-onnx:

    PRT_TTS_PYTHON                                        a Python with kokoro-onnx installed, if set
    ~/.local/share/public-records-toolkit/tts/bin/python  the toolkit's own environment (Collect > Connectors > Set up read-aloud)

The model files live in ~/.local/share/public-records-toolkit/tts/models (PRT_TTS_MODELS): kokoro-v1.0.onnx (or the smaller int8 file) and
voices-v1.0.bin. One worker process stays loaded while the server runs, so each part takes about as long to make as a fraction of its playing time.

Text is prepared deterministically (prepare_text): Markdown marks dropped, links read by their text, case references, dates, months and money written
out the way they are said. Long text is split into parts of a few sentences (split_parts) so playback starts quickly and the next part is made while
one plays. Audio is cached per case in <case>/runs/tts-cache (the text is case data: it stays with the case), oldest first out past CACHE_MB."""
import hashlib, json, os, re, shutil, subprocess, sys, threading, time
from pathlib import Path

HOME = Path.home() / ".local" / "share" / "public-records-toolkit" / "tts"
VENV = HOME / "bin" / "python"
MODELS = Path(os.environ.get("PRT_TTS_MODELS") or HOME / "models")
WORKER = Path(__file__).resolve().parents[1] / "tools" / "tts_worker.py"
MODEL_FILES = {"standard": "kokoro-v1.0.onnx", "small": "kokoro-v1.0.int8.onnx"}
VOICES_FILE = "voices-v1.0.bin"
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MAX_TEXT = 40000           # characters one request may read
PART = 420                 # characters per part, about 25 seconds of speech (made in about a third of that on a desktop CPU)
FIRST = 80                 # the first part is short (about a second to make), and each part after it about twice the last, up to PART: a part
                           # takes about a third of its playing time to make, so the next one is always ready before the one playing ends
CACHE_MB = 400
SPEEDS = (0.8, 0.9, 1.0, 1.1, 1.25, 1.5)

# The voices offered first: Kokoro's best-rated English voices. Every voice in the voices file can be used; these have names people can pick from.
VOICES = [
    ("af_heart", "Heart (US, female)"), ("af_bella", "Bella (US, female)"), ("af_nicole", "Nicole (US, female, soft)"), ("af_sarah", "Sarah (US, female)"),
    ("am_michael", "Michael (US, male)"), ("am_fenrir", "Fenrir (US, male)"), ("am_puck", "Puck (US, male)"), ("am_eric", "Eric (US, male)"),
    ("bf_emma", "Emma (UK, female)"), ("bf_isabella", "Isabella (UK, female)"), ("bm_george", "George (UK, male)"), ("bm_fable", "Fable (UK, male)"),
]
DEFAULT_VOICE = "af_heart"

# Presets: original voices made from Kokoro's own (a weighted blend of voice styles), with their own pace, a sound treatment and an opening chirp.
# None imitates a real person. fx names an ffmpeg filter chain below; chirp opens the first part of a reading.
PRESETS = {
    "x_computer": {"label": "Ship's computer A (original sci-fi voice)", "blend": {"af_sarah": 0.5, "af_nicole": 0.3, "bf_isabella": 0.2}, "speed": 0.94,
                   "fx": "computer", "chirp": True},
    "x_computerb": {"label": "Ship's computer B (softer)", "blend": {"af_nicole": 0.6, "af_sarah": 0.4}, "speed": 0.94, "fx": "computer", "chirp": True},
    "x_computerc": {"label": "Ship's computer C (crisper, British)", "blend": {"bf_emma": 0.5, "af_sarah": 0.5}, "speed": 0.94, "fx": "computer", "chirp": True},
}
VOICES += [(k, v["label"]) for k, v in PRESETS.items()]
FX = {
    # a bridge intercom: the very low and very high ends trimmed, evened out, and a short, soft room reflection
    "computer": "highpass=f=170,lowpass=f=7800,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2,aecho=0.85:0.55:24|41:0.16|0.09,volume=0.95",
}
# an original two-tone chirp (rising), soft edges so it does not click
CHIRP = ("sine=f=1480:d=0.065:sample_rate=24000,afade=t=in:d=0.008,afade=t=out:st=0.05:d=0.015,volume=0.2[c1];"
         "anullsrc=r=24000:cl=mono,atrim=0:0.03[g1];"
         "sine=f=1975:d=0.09:sample_rate=24000,afade=t=in:d=0.008,afade=t=out:st=0.07:d=0.02,volume=0.2[c2];"
         "anullsrc=r=24000:cl=mono,atrim=0:0.22[g2];")

class TTSError(RuntimeError):
    pass

# ---------- the engine ----------

def engine():
    """The Python that runs the worker, or None when read-aloud is not set up."""
    for py in (os.environ.get("PRT_TTS_PYTHON"), str(VENV) if VENV.exists() else None, sys.executable):
        if py and subprocess.run([py, "-c", "import kokoro_onnx"], capture_output=True).returncode == 0:
            return py
    return None

def model_path():
    """The model file to use: the standard one when present, else the small one; None when neither has been fetched."""
    for k in ("standard", "small"):
        p = MODELS / MODEL_FILES[k]
        if p.exists() and p.stat().st_size > 1_000_000:
            return p
    return None

_status = {"at": 0, "value": None}

def status(fresh=False):
    """{ready, problem, model, voices}: whether read-aloud can run here and, if not, what to do. Checked at most once a minute."""
    if not fresh and _status["value"] and time.time() - _status["at"] < 60:
        return _status["value"]
    py, model, voices = engine(), model_path(), (MODELS / VOICES_FILE)
    problem = ("read-aloud is not set up on this machine: run \"Set up read-aloud on this machine\" on Collect > Connectors" if not py else
               "the voice model has not been fetched: run \"Set up read-aloud on this machine\" on Collect > Connectors" if not model or not voices.exists() else "")
    v = {"ready": not problem, "problem": problem, "model": model.name if model else "", "voices": [{"id": i, "label": l} for i, l in VOICES], "default": DEFAULT_VOICE,
         "speeds": list(SPEEDS)}
    _status.update(at=time.time(), value=v)
    return v

class Worker:
    """One long-lived tools/tts_worker.py process: the model is loaded once. Requests are one JSON line each way, one at a time."""
    def __init__(self):
        self.proc, self.lock = None, threading.Lock()

    def _start(self):
        py, model = engine(), model_path()
        if not py or not model or not (MODELS / VOICES_FILE).exists():
            raise TTSError(status(fresh=True)["problem"] or "read-aloud is not set up")
        self.proc = subprocess.Popen([py, str(WORKER), str(model), str(MODELS / VOICES_FILE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)
        hello = json.loads(self.proc.stdout.readline() or "{}")
        if not hello.get("ready"):
            self.stop()
            raise TTSError("the voice model could not be loaded: " + str(hello.get("error") or "no detail")[:300])
        self.voices = set(hello.get("voices") or ())

    def say(self, text, voice, speed, out):
        """Write `text` spoken by `voice` (a voice id or a preset id) to the WAV file `out`. Returns seconds of audio."""
        pre = PRESETS.get(voice)
        blend = pre["blend"] if pre else None
        with self.lock:
            for attempt in (1, 2):                                   # a worker that died (killed, out of memory) is started again once
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                if (set(blend) if blend else {voice}) - self.voices:
                    raise TTSError(f"no voice named {voice}")
                req = {"text": text, "voice": voice, "speed": speed * (pre["speed"] if pre else 1.0), "lang": lang_of(voice), "out": str(out)}
                if blend:
                    req["blend"] = blend
                try:
                    self.proc.stdin.write(json.dumps(req) + "\n")
                    self.proc.stdin.flush()
                    r = json.loads(self.proc.stdout.readline() or "{}")
                except (BrokenPipeError, ValueError):
                    self.stop(); r = {}
                    if attempt == 2:
                        raise TTSError("the read-aloud worker stopped")
                    continue
                if r.get("error"):
                    raise TTSError(str(r["error"])[:300])
                return float(r.get("seconds") or 0)

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.kill(); self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
            for f in (self.proc.stdin, self.proc.stdout):
                try:
                    f and f.close()
                except OSError:
                    pass
            self.proc = None

WORKER_PROC = Worker()

def warm():
    """Start the worker in the background when read-aloud is ready and it is not running (a page with a speaker button asks for this), so the first
    press does not wait for the model to load."""
    w = WORKER_PROC
    if w.proc is not None and w.proc.poll() is None or not status()["ready"] or not w.lock.acquire(blocking=False):
        return
    def go():
        try:
            if w.proc is None or w.proc.poll() is not None:
                w._start()
        except TTSError:
            pass
        finally:
            w.lock.release()
    threading.Thread(target=go, daemon=True).start()

def lang_of(voice):
    if voice in PRESETS:
        voice = max(PRESETS[voice]["blend"], key=PRESETS[voice]["blend"].get)
    return "en-gb" if voice[:1] == "b" else "en-us"

# ---------- text ----------

MONTHS = {"jan": "January", "feb": "February", "mar": "March", "apr": "April", "jun": "June", "jul": "July", "aug": "August", "sep": "September",
          "sept": "September", "oct": "October", "nov": "November", "dec": "December"}
FULL_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
ABBR = [(r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"\betc\.", "and so on"), (r"\bvs\.?(?=\s)", "versus"), (r"\bapprox\.", "about"),
        (r"\bDr\.(?=\s+[A-Z])", "Doctor"), (r"\bMr\.(?=\s+[A-Z])", "Mister"), (r"\bMrs\.(?=\s+[A-Z])", "Missus"), (r"\bMs\.(?=\s+[A-Z])", "Miz"),
        (r"\bSt\.(?=\s+[A-Z])", "Saint"), (r"\bNo\.(?=\s*\d)", "number"), (r"\bR\.C\.", "Revised Code"), (r"&", " and "), (r"\s/\s", " or "), (r"§+", "section ")]
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()

def _two(n):
    return ONES[n] if n < 20 else TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")

def year_words(y, plural=False):
    """A year as it is said: 1986 nineteen eighty-six, 1905 nineteen oh five, 1900 nineteen hundred, 2000 two thousand, 2009 two thousand nine,
    2024 twenty twenty-four. `plural`: the decade or century ("the 1990s": nineteen nineties)."""
    hi, lo = divmod(int(y), 100)
    if hi == 20 and lo < 10:
        w = "two thousand" + (f" {ONES[lo]}" if lo else "")
    else:
        w = f"{_two(hi)} " + ("hundred" if lo == 0 else f"oh {ONES[lo]}" if lo < 10 else _two(lo))
    if plural:
        w = w[:-1] + "ies" if w.endswith("y") else w + ("es" if w.endswith("x") else "s")
    return w

STREET = {"dr": "Drive", "ave": "Avenue", "av": "Avenue", "st": "Street", "rd": "Road", "blvd": "Boulevard", "ln": "Lane", "ct": "Court", "pl": "Place",
          "pkwy": "Parkway", "hwy": "Highway", "cir": "Circle", "ter": "Terrace", "terr": "Terrace", "trl": "Trail", "sq": "Square", "pk": "Pike",
          "pike": "Pike", "way": "Way", "aly": "Alley", "xing": "Crossing", "expy": "Expressway", "fwy": "Freeway", "tpke": "Turnpike"}
UNIT = {"apt": "apartment", "ste": "suite", "fl": "floor", "rm": "room", "bldg": "building", "unit": "unit", "#": "number"}
DIRS = {"n": "North", "s": "South", "e": "East", "w": "West", "ne": "Northeast", "nw": "Northwest", "se": "Southeast", "sw": "Southwest"}
STATES = {"OH": "Ohio", "MI": "Michigan", "KY": "Kentucky", "IN": "Indiana", "PA": "Pennsylvania", "TN": "Tennessee", "WV": "West Virginia", "IL": "Illinois",
          "NY": "New York", "GA": "Georgia", "TX": "Texas", "FL": "Florida", "CA": "California", "NC": "North Carolina", "SC": "South Carolina", "VA": "Virginia",
          "MD": "Maryland", "DC": "D C", "AL": "Alabama", "MS": "Mississippi", "MO": "Missouri", "WI": "Wisconsin", "MN": "Minnesota", "DE": "Delaware", "NJ": "New Jersey"}
ADDRESS = re.compile(r"\b(\d{1,6}[A-Za-z]?)\s+(?:([NSEW]|N[EW]|S[EW])\.?\s+)?((?:[A-Za-z0-9][\w'.-]*\s+){0,3}?[A-Za-z][\w'-]*)\s+(%s)\b(?:\.(?!\s+(?-i:[A-Z])|\s*$))?" % "|".join(sorted(STREET, key=len, reverse=True)), re.I)   # a period that ends the sentence stays

def _address(m):
    num, d, name, suf = m.groups()
    if not (name[:1].isupper() or name[:1].isdigit()):
        return m.group(0)                                         # "3 people st..." is not an address
    return f"{num} " + (f"{DIRS[d.lower()]} " if d else "") + f"{name} {STREET[suf.lower()]}"

def addresses(t):
    """Street addresses read as said: 306 Pauly Dr is "306 Pauly Drive" (Dr. before a name stays Doctor), S Ludlow St "South Ludlow Street",
    Apt 7 "apartment 7", OH 45402 "Ohio, 4 5 4 0 2"."""
    t = ADDRESS.sub(_address, t)
    t = re.sub(r"\b(%s)\.?\s*(?=#?\s*\w*\d)" % "|".join(k for k in UNIT if k != "#"), lambda m: UNIT[m.group(1).lower()] + " ", t, flags=re.I)
    t = re.sub(r"\b(%s)\s+(\d{5})(?:-(\d{4}))?\b" % "|".join(STATES), lambda m: f"{STATES[m.group(1)]}, {' '.join(m.group(2))}" + (f", {' '.join(m.group(3))}" if m.group(3) else ""), t)
    return t

REF = re.compile(r"\b(?:(DOC|NAR|CAP|CLM|BIZ|ID)-)?EV-0*(\d+)\b")

def _money(m):
    whole, cents = m.group(1).replace(",", ""), m.group(2)
    scale = {"k": " thousand", "m": " million", "b": " billion"}.get((m.group(3) or "").lower(), "")
    if scale:
        return f"{m.group(1)}{('.' + cents) if cents else ''}{scale} dollars"
    s = f"{int(whole):,} dollar{'s' if whole != '1' else ''}"
    return s + (f" and {int(cents)} cent{'s' if cents != '01' else ''}" if cents and int(cents) else "")

def _iso(m):
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{FULL_MONTHS[mo - 1]} {d}, {y}" if 1 <= mo <= 12 and 1 <= d <= 31 else m.group(0)

def prepare_text(text):
    """Text as it should be said: Markdown and links reduced to their words, references and dates written out. Deterministic."""
    t = str(text or "")
    t = re.sub(r"```.*?```", " ", t, flags=re.S)                                   # code blocks are not read
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)                                     # images
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)                                  # [text](link) -> text
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"\[AI narrative (\d{4}-\d{2}-\d{2})\]", r"AI narrative, written \1.", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*(.+?)\s*#*\s*$", r"\1.", t, flags=re.M)           # headings end a sentence
    t = re.sub(r"^\s*>\s?", "", t, flags=re.M)
    t = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", t, flags=re.M)                     # list marks
    t = re.sub(r"^\s*\|?\s*:?-{3,}.*$", "", t, flags=re.M)                          # table rules
    t = t.replace("|", ", ")
    t = re.sub(r"(\*\*|__|\*|_|`|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", t)                 # emphasis and code marks
    t = re.sub(r"[*_`#]{2,}", " ", t)
    t = REF.sub(lambda m: {"DOC": "the review of ", "NAR": "the narrative of ", "CAP": "the capture task for ", "CLM": "re-check of finding ", "BIZ": "the business task for ",
                           "ID": "the identity task for "}.get(m.group(1) or "", "") + f"evidence {int(m.group(2))}", t)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _iso, t)
    t = addresses(t)                                                               # before the titles below: "Pauly Dr" is a street, "Dr. Lawrence" a doctor
    t = re.sub(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?(?:\s?([kKmMbB])\b)?", _money, t)
    t = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.(?=\s*\d)", lambda m: MONTHS[m.group(1).lower()], t)
    for pat, rep in ABBR:
        t = re.sub(pat, rep, t)
    t = re.sub(r"(\d)\s?%", r"\1 percent", t)
    t = re.sub(r"\bDr\b\.?(?=\s+[A-Z])", "Doctor", t)                              # "Dr Lawrence", no period
    t = re.sub(r"(?<=\d)\s?[–—-]\s?(?=\d)", " to ", t)                             # 2014-2017, 3–4
    t = re.sub(r"\s*[—–]\s*", ", ", t)
    t = re.sub(r"(?<![\d,.$#/])(19\d\d|20\d\d)(')?(s)?(?!\d|,\d|\.\d)", lambda m: year_words(m.group(1), bool(m.group(3))), t)   # after "2014-2017" became "2014 to 2017"
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{2,}", "\n\n", t)
    return "\n".join(x.strip() for x in t.splitlines()).strip()

SENT = re.compile(r"(?<=[.!?:;])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")

def _cut(s, limit):
    """A sentence longer than about `limit`: (head, rest), cut at the last comma, semicolon or colon before the limit, else at a space."""
    for sep in (", ", "; ", ": ", " and ", " "):
        i = s.rfind(sep, limit // 3, int(limit * 1.2))
        if i > 0:
            return s[:i + (1 if sep.strip() else 0)].strip(), s[i + len(sep):].strip()
    return s[:limit], s[limit:].strip()

def split_parts(text, size=PART, first=None):
    """Prepared text in parts of whole sentences, about `size` characters each (paragraphs start a new part when the current one is half full).
    `first`: a smaller size for the first part; each later part may be twice the one before, up to `size` (playback starts quickly, and the
    next part is made while one plays). A sentence much longer than its part's size is cut at a comma."""
    parts, cur = [], ""
    def lim():
        return min(size, first * 2 ** len(parts)) if first else size
    def push():
        nonlocal cur
        if cur:
            parts.append(cur); cur = ""
    for para in [p.strip() for p in text.split("\n\n") if p.strip()]:
        para = " ".join(para.split())
        if cur and len(cur) >= lim() // 2:
            push()
        pending = SENT.split(para)
        while pending:
            sent = pending.pop(0)
            if not cur and len(sent) > lim() * 1.25 and (first or len(sent) > size * 2):
                head, rest = _cut(sent, lim())
                parts.append(head)
                if rest:
                    pending.insert(0, rest)
                continue
            if cur and len(cur) + 1 + len(sent) > lim():
                push()
                pending.insert(0, sent); continue
            cur = (cur + " " + sent).strip()
    push()
    return parts

# ---------- parts and the cache ----------

def cache_dir(case):
    d = Path(case) / "runs" / "tts-cache"
    d.mkdir(parents=True, exist_ok=True)
    return d

def part_id(text, voice, speed, model="", extra=""):
    return hashlib.sha256(json.dumps([text, voice, speed, model or (model_path().name if model_path() else "")] + ([extra] if extra else [])).encode()).hexdigest()[:32]

def plan(case, text, voice=None, speed=1.0):
    """Split `text` for reading: [{id, chars}] (each part's text is kept beside its future audio, so audio() needs only the id)."""
    text = str(text or "")
    if not text.strip():
        raise ValueError("nothing to read")
    if len(text) > MAX_TEXT:
        raise ValueError(f"the text is too long to read aloud at once ({len(text):,} characters; the limit is {MAX_TEXT:,})")
    voice = voice or DEFAULT_VOICE
    if not re.fullmatch(r"[a-z]{2}_[a-z]+", voice) and voice not in PRESETS:
        raise ValueError("no such voice")
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        raise ValueError("speed must be a number")
    if not 0.5 <= speed <= 2.0:
        raise ValueError("speed must be between 0.5 and 2")
    d, out = cache_dir(case), []
    chirp = bool(PRESETS.get(voice, {}).get("chirp"))
    for i, p in enumerate(split_parts(prepare_text(text), PART, FIRST)):
        lead = chirp and i == 0                                                  # the chirp opens a reading, not every part
        pid = part_id(p, voice, speed, extra=f"{FX.get(PRESETS[voice].get('fx'), '')}|{lead}" if voice in PRESETS else "")
        j = d / f"{pid}.json"
        if not j.exists():
            j.write_text(json.dumps({"text": p, "voice": voice, "speed": speed, "chirp": lead}))
        out.append({"id": pid, "chars": len(p)})
    if not out:
        raise ValueError("nothing to read")
    return out

def audio(case, pid):
    """The audio file for part `pid` (made now when not cached): an Ogg Opus file when ffmpeg is here (about a tenth of the size), else WAV."""
    if not re.fullmatch(r"[0-9a-f]{32}", pid or ""):
        raise LookupError("no such part")
    d = cache_dir(case)
    for ext in (".ogg", ".wav"):
        if (d / f"{pid}{ext}").exists():
            os.utime(d / f"{pid}{ext}")
            return d / f"{pid}{ext}"
    j = d / f"{pid}.json"
    if not j.exists():
        raise LookupError("no such part: read the text again")
    spec = json.loads(j.read_text())
    wav = d / f"{pid}.tmp.wav"
    WORKER_PROC.say(spec["text"], spec["voice"], spec["speed"], wav)
    out = d / f"{pid}.wav"
    if shutil.which("ffmpeg"):
        ogg = d / f"{pid}.tmp.ogg"
        fx = FX.get(PRESETS.get(spec["voice"], {}).get("fx"), "")
        if spec.get("chirp"):
            graph = ["-filter_complex", CHIRP + f"[0:a]{fx or 'anull'}[s];[c1][g1][c2][g2][s]concat=n=5:v=0:a=1[o]", "-map", "[o]"]
        else:
            graph = ["-af", fx] if fx else []
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), *graph, "-c:a", "libopus", "-b:a", "40k", "-f", "ogg", str(ogg)], capture_output=True, timeout=120)
        if r.returncode == 0 and ogg.exists():
            ogg.replace(d / f"{pid}.ogg"); wav.unlink(missing_ok=True); out = d / f"{pid}.ogg"
    if out.suffix == ".wav":
        wav.replace(out)
    _trim(d)
    return out

def _trim(d, limit=None):
    """Keep the cache under CACHE_MB: the least recently played audio goes first (its text stays, so it can be made again)."""
    limit = (limit if limit is not None else CACHE_MB) * 1024 * 1024
    files = sorted((p for p in d.iterdir() if p.suffix in (".ogg", ".wav") and ".tmp" not in p.name), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    for p in files:
        if total <= limit:
            break
        total -= p.stat().st_size; p.unlink(missing_ok=True)
