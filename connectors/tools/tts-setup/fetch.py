#!/usr/bin/env python3
"""Set up read-aloud. stdin: {"case_dir", "model"?: "standard"|"small"}; stdout: a JSON summary.
Creates ~/.local/share/public-records-toolkit/tts (a separate Python environment), installs kokoro-onnx there, fetches the model and voices files
(their SHA-256 is printed and kept beside them), and reads one sentence to prove it works. Does nothing that is already done. Standard library only."""
import hashlib, json, subprocess, sys, tempfile, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from datastore import tts

PACKAGES = ["onnxruntime>=1.20.1", "numpy>=2.0.2", "phonemizer>=3.4.0", "espeakng-loader>=0.2.4"]

def fetch(name):
    dest = tts.MODELS / name
    if dest.exists() and dest.stat().st_size > 1_000_000:
        return f"{name} already here"
    tts.MODELS.mkdir(parents=True, exist_ok=True)
    part, h = dest.with_suffix(dest.suffix + ".part"), hashlib.sha256()
    req = urllib.request.Request(tts.RELEASE + name, headers={"User-Agent": "public-records-toolkit"})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk); h.update(chunk)
    if part.stat().st_size < 1_000_000:
        part.unlink(); raise SystemExit(f"{name}: the download was too small; try again later")
    part.replace(dest)
    (tts.MODELS / (name + ".sha256")).write_text(f"{h.hexdigest()}  {name}\n")
    return f"fetched {name} ({dest.stat().st_size / 1e6:.0f} MB, SHA-256 {h.hexdigest()[:16]}…)"

def main():
    a = json.load(sys.stdin)
    which = str(a.get("model") or "standard").strip().lower()
    if which not in tts.MODEL_FILES:
        raise SystemExit("model must be standard or small")
    steps = []
    if not tts.engine():
        venv = tts.VENV.parents[1]
        if not tts.VENV.exists():
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True)
            steps.append(f"created {venv}")
        pip = [str(tts.VENV), "-m", "pip", "install", "-q"]
        p = subprocess.run(pip + PACKAGES, capture_output=True, text=True, timeout=3000)
        if p.returncode == 0:                                       # kokoro-onnx itself is pure Python; its metadata stops at Python 3.13, its libraries do not
            p = subprocess.run(pip + ["--no-deps", "--ignore-requires-python", "kokoro-onnx"], capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            raise SystemExit("installing kokoro-onnx failed: " + (p.stderr.strip().splitlines() or ["no detail"])[-1][:300])
        steps.append("installed kokoro-onnx")
    py = tts.engine()
    if not py:
        raise SystemExit("kokoro-onnx is installed but cannot be loaded")
    steps.append(fetch(tts.MODEL_FILES[which]))
    steps.append(fetch(tts.VOICES_FILE))
    with tempfile.TemporaryDirectory() as d:                         # one sentence, to prove the model loads and speaks
        tts.WORKER_PROC.stop()
        secs = tts.WORKER_PROC.say("Read aloud is ready.", tts.DEFAULT_VOICE, 1.0, Path(d) / "check.wav")
        tts.WORKER_PROC.stop()
    steps.append(f"test sentence spoken ({secs:.1f} s of audio)")
    print(json.dumps({"summary": "read-aloud is ready: " + "; ".join(steps), "engine": py, "model": tts.MODEL_FILES[which]}))

if __name__ == "__main__":
    main()
