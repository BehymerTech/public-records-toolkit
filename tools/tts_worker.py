#!/usr/bin/env python3
"""The read-aloud engine (datastore/tts.py starts it; not run by hand). Runs under the Python that has kokoro-onnx.

usage: tts_worker.py <model.onnx> <voices.bin>
Prints {"ready": true, "voices": [...]} once the model is loaded (or {"ready": false, "error": ...}), then reads one JSON request per line,
{"text", "voice", "speed", "lang", "out"}, writes `out` as a 16-bit mono WAV, and answers {"ok": true, "seconds": n} or {"error": "..."}.
CPU only. Never reads or writes anything but the files it is given."""
import json, os, sys, wave

def main(argv):
    os.environ.setdefault("ONNX_PROVIDER", "CPUExecutionProvider")
    try:
        import numpy as np
        from kokoro_onnx import Kokoro
        import onnxruntime as ort
        so = ort.SessionOptions()                                        # one thread per physical core: hyper-threads make it slower, not faster
        so.intra_op_num_threads = int(os.environ.get("PRT_TTS_THREADS") or max(1, (os.cpu_count() or 2) // 2))
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        try:
            k = Kokoro.from_session(ort.InferenceSession(argv[1], so, providers=["CPUExecutionProvider"]), argv[2])
        except Exception:                                                # an older kokoro-onnx without from_session: its own defaults
            k = Kokoro(argv[1], argv[2])
        voices = sorted(k.get_voices())
    except Exception as e:                                             # report, do not crash: the server shows the reason
        print(json.dumps({"ready": False, "error": f"{type(e).__name__}: {e}"}), flush=True)
        return 1
    print(json.dumps({"ready": True, "voices": voices}), flush=True)
    for line in sys.stdin:
        try:
            r = json.loads(line)
            voice = str(r["voice"])
            if r.get("blend"):                                            # a preset: a weighted mix of voice styles
                ws = {str(v): float(w) for v, w in r["blend"].items()}
                voice = sum(np.asarray(k.get_voice_style(v), dtype="float32") * (w / sum(ws.values())) for v, w in ws.items()).astype("float32")
            samples, rate = k.create(str(r["text"]), voice=voice, speed=float(r.get("speed") or 1.0), lang=str(r.get("lang") or "en-us"))
            pcm = (np.clip(np.asarray(samples, dtype="float32"), -1.0, 1.0) * 32767).astype("<i2").tobytes()
            with wave.open(str(r["out"]), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(rate)); w.writeframes(pcm)
            print(json.dumps({"ok": True, "seconds": round(len(pcm) / 2 / int(rate), 2)}), flush=True)
        except Exception as e:
            print(json.dumps({"error": f"{type(e).__name__}: {e}"}), flush=True)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
