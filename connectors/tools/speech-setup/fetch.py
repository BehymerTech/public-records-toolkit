#!/usr/bin/env python3
"""Set up speech to text. stdin: {"case_dir", "model"?}; stdout: a JSON summary.
Creates ~/.local/share/public-records-toolkit/stt (a separate Python environment), installs faster-whisper there, and loads the model once so it
is downloaded and cached. Does nothing that is already done. Standard library only."""
import json, os, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from datastore import speech

def main():
    a = json.load(sys.stdin)
    model = str(a.get("model") or speech.MODEL).strip()
    if model not in ("tiny.en", "base.en", "small.en", "medium.en", "small", "medium", "large-v3"):
        raise SystemExit("model must be one of tiny.en, base.en, small.en, medium.en, small, medium, large-v3")
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is not installed: install it from your system's package manager first")
    steps = []
    if not speech.engine():
        venv = speech.VENV.parents[1]
        if not speech.VENV.exists():
            subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True)
            steps.append(f"created {venv}")
        p = subprocess.run([str(speech.VENV), "-m", "pip", "install", "-q", "faster-whisper"], capture_output=True, text=True, timeout=3000)
        if p.returncode != 0:
            raise SystemExit("installing faster-whisper failed: " + (p.stderr.strip().splitlines() or ["no detail"])[-1][:300])
        steps.append("installed faster-whisper")
    py = speech.engine()
    if not py:
        raise SystemExit("faster-whisper is installed but cannot be loaded")
    p = subprocess.run([py, "-c", f"from faster_whisper import WhisperModel; WhisperModel({model!r}, device='cpu', compute_type='int8')"], capture_output=True, text=True, timeout=3000)
    if p.returncode != 0:
        raise SystemExit("the model could not be loaded: " + (p.stderr.strip().splitlines() or ["no detail"])[-1][:300])
    steps.append(f"model {model} ready")
    print(json.dumps({"summary": "speech to text is ready: " + "; ".join(steps), "engine": py, "model": model}))

if __name__ == "__main__":
    main()
