"""Speech-to-text worker, run by datastore/speech.py with the Python that has faster-whisper installed (it may be a separate environment).
argv: <media file> <model> <threads>; stdout: JSON {"segments": [[start, end, text], ...], "duration", "model", "engine"}.
The audio is decoded by ffmpeg (16 kHz mono) and transcribed on this machine; nothing is sent anywhere. Greedy decoding with voice-activity
filtering, so the same file and model give the same transcript."""
import json, subprocess, sys

def main():
    path, model, threads = sys.argv[1], sys.argv[2], int(sys.argv[3])
    import numpy as np
    import faster_whisper
    from faster_whisper import WhisperModel
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True)
    if raw.returncode != 0:
        raise SystemExit("ffmpeg could not read the audio: " + raw.stderr.decode("utf-8", "replace")[-300:])
    audio = np.frombuffer(raw.stdout, np.float32)
    if not len(audio):
        print(json.dumps({"segments": [], "duration": 0, "model": model, "engine": f"faster-whisper {faster_whisper.__version__}"})); return
    m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
    segs, _ = m.transcribe(audio, language="en" if model.endswith(".en") else None, beam_size=1, temperature=0.0, vad_filter=True, condition_on_previous_text=False)
    out = [[round(s.start, 2), round(s.end, 2), s.text.strip()] for s in segs if s.text.strip()]
    print(json.dumps({"segments": out, "duration": round(len(audio) / 16000, 1), "model": model, "engine": f"faster-whisper {faster_whisper.__version__}"}))

if __name__ == "__main__":
    main()
