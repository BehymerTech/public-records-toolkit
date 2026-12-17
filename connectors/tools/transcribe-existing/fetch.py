#!/usr/bin/env python3
"""Transcribe recordings already in evidence. stdin: {"case_dir", "items"?, "limit"?, "redo"?}; stdout: a JSON summary.
Finds audio and video files in evidence item folders (originals/ or any other folder of the item), transcribes each one that has no transcript
yet (datastore/speech.py) and adds the transcript to the item with a "text-added" line in its chain of custody. An older item that keeps a
manifest.csv also gets the file text/<name>-transcript.txt and a manifest line, as the OCR job does. Recordings already tried are listed in
<case>/config/state/transcribe-existing.json so one that fails is not retried every run. Standard library only."""
import datetime as dt, importlib.util, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

def media_files(d):
    return sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() in speech.MEDIA and "text" not in p.relative_to(d).parts[:1])

def ocr_tools():
    spec = importlib.util.spec_from_file_location("ocr_existing", ROOT / "connectors" / "tools" / "ocr-existing" / "fetch.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

from datastore import ingest, layout, speech, store

def main():
    a = json.load(sys.stdin)
    case = Path(a["case_dir"])
    only = {x.strip().upper() for x in str(a.get("items") or "").split(",") if x.strip()}
    redo = {x.strip().upper() for x in str(a.get("redo") or "").split(",") if x.strip()}
    limit = max(1, min(int(a.get("limit") or 5), 50))
    if not speech.available():
        raise SystemExit("speech to text is not installed on this machine (faster-whisper and ffmpeg): see the README, Transcribing audio and video")
    state_f = case / "config" / "state" / "transcribe-existing.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {}
    con = store.connect(case / "datastore" / "case.db")
    todo = []
    for d in sorted(layout.evidence_items_dir(case).glob("EV-*")):
        ev = d.name[:7]
        if only and ev not in only:
            continue
        have = {r[0].rsplit("/", 1)[-1] for r in con.execute("SELECT path FROM evidence_files WHERE ev_id=? AND role='text'", (ev,))}
        for f in media_files(d):
            key = f"{ev}/{f.relative_to(d).as_posix()}"
            name = f"{f.stem[:80]}-transcript.txt"
            if ev not in redo and (name in have or key in state):
                continue
            todo.append((ev, d, f, key, name))
    done, failed, today = [], [], dt.date.today().isoformat()
    ocr = None
    for ev, d, f, key, name in todo[:limit]:
        try:
            r = speech.transcribe(f)
        except speech.SpeechError as e:
            failed.append(f"{ev} {f.name}: {e}"); state[key] = f"failed {today}"
        else:
            text = speech.as_text(r, f.name)
            rel = f.relative_to(d).as_posix()
            if (d / "manifest.csv").exists():                          # an older item: the transcript is also a file beside the original
                (d / "text").mkdir(exist_ok=True)
                out = d / "text" / name
                out.write_text(text, encoding="utf-8")
                with open(d / "chain-of-custody.md", "a") as cc:
                    cc.write(f"\n{today}: {rel} transcribed on this machine ({r['engine']}, model {r['model']}) and added as text/{name}; the recording was not changed. A machine transcript can mishear names.\n")
                ocr = ocr or ocr_tools()
                ocr.list_in_manifest(d / "manifest.csv", d, [out])
                ingest.ingest_evidence(con, case, only={ev})
            else:
                ingest.add_text(con, case, ev, name, text, tool="tool-transcribe-existing", original=rel, engine=r["engine"], model=r["model"],
                                note="speech to text on this machine; the recording was not changed; a machine transcript can mishear names")
            con.commit()
            done.append(f"{ev} {f.name} ({speech.stamp(r['duration'])})"); state[key] = today
        state_f.parent.mkdir(parents=True, exist_ok=True)
        state_f.write_text(json.dumps(state, indent=1, sort_keys=True))
    if done:
        store.rebuild_search(con); con.commit()
    con.close()
    print(json.dumps({"summary": f"transcribed {len(done)} recording(s); {len(failed)} failed; {max(0, len(todo) - limit)} still waiting",
                      "transcribed": done, "failed": failed, "waiting": max(0, len(todo) - limit)}))

if __name__ == "__main__":
    main()
