#!/usr/bin/env python3
"""Read evidence that was saved without text. stdin: {"case_dir", "limit"?, "redo"?, "dpi"?}; stdout: a JSON summary.
For each evidence item with an original PDF or image and little or no text, runs the toolkit's tool-pdf-ocr on every such original, saves the result
as <item>/text/<original name>.txt, appends it to manifest.csv with its SHA-256, adds a line to chain-of-custody.md and re-indexes the item.
Items already tried are listed in <case>/config/state/ocr-existing.json so an image with no readable text is not retried every run. Standard library only."""
import datetime as dt, hashlib, json, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
IMG = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
MIN_CHARS = 200

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()

def originals(d):
    out = [p for p in (d / "originals").glob("*") if p.is_file()] if (d / "originals").is_dir() else []
    out += [p for p in d.glob("*") if p.is_file() and p.name not in ("manifest.csv", "chain-of-custody.md", "content.md", "source.json", "text_extract.txt")]
    return sorted(p for p in out if p.suffix.lower() in IMG)

def text_chars(d):
    files = list((d / "text").glob("*.txt")) if (d / "text").is_dir() else []
    files += [d / "text_extract.txt"] if (d / "text_extract.txt").exists() else []
    return sum(len(p.read_text(errors="replace").strip()) for p in files)

def main():
    a = json.load(sys.stdin)
    from datastore import ingest, layout, store
    case = Path(a["case_dir"])
    limit = max(1, min(int(a.get("limit") or 10), 200))
    redo = {x.strip().upper() for x in str(a.get("redo") or "").split(",") if x.strip()}
    state_f = case / "config" / "state" / "ocr-existing.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {}
    items = layout.evidence_items_dir(case)
    todo = []
    for d in sorted(items.glob("EV-*")):
        ev = d.name[:7]
        if (ev in state or text_chars(d) >= MIN_CHARS) and ev not in redo:
            continue
        if originals(d) and (d / "manifest.csv").exists():
            todo.append((ev, d))
    batch = todo[:limit]
    done, empty, failed = [], [], []
    today = dt.date.today().isoformat()
    for ev, d in batch:
        wrote = []
        for src in originals(d):
            with tempfile.TemporaryDirectory() as tmp:
                p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "pdf-ocr",
                                   input=json.dumps({"file": str(src), "work_dir": tmp, "dpi": int(a.get("dpi") or 200)}), capture_output=True, text=True, timeout=3000)
                if p.returncode != 0:
                    failed.append(f"{ev} {src.name}: {(p.stderr.strip() or p.stdout.strip())[:150]}"); continue
                for t in sorted((Path(tmp) / "text").glob("*.txt")):
                    body = t.read_text(errors="replace")
                    if len(body.strip()) < 20:
                        continue
                    (d / "text").mkdir(exist_ok=True)
                    out = d / "text" / f"{src.stem[:80]}-ocr.txt"
                    out.write_text(body)
                    wrote.append(out)
        if wrote:
            with open(d / "chain-of-custody.md", "a") as cc:
                cc.write(f"\n{today}: text read from the original by OCR (tool-ocr-existing) and added as {', '.join('text/' + o.name for o in wrote)}; the original was not changed. OCR can contain errors.\n")
            rows = [l for l in (d / "manifest.csv").read_text().splitlines() if l.strip()]
            rows = [f"chain-of-custody.md,{sha(d / 'chain-of-custody.md')}" if l.startswith("chain-of-custody.md,") else l for l in rows]      # the custody log grew; its listed hash follows
            have = {l.split(",")[0] for l in rows}
            rows += [f"text/{o.name},{sha(o)}" for o in wrote if f"text/{o.name}" not in have]
            (d / "manifest.csv").write_text("\n".join(rows) + "\n")
            con = store.connect(case / "datastore" / "case.db")
            try:
                ingest.ingest_evidence(con, case, only={ev})
            finally:
                con.close()
            done.append(ev)
        else:
            empty.append(ev)
        state[ev] = today
        state_f.parent.mkdir(parents=True, exist_ok=True)
        state_f.write_text(json.dumps(state, indent=1, sort_keys=True))
    print(json.dumps({"summary": f"read {len(done)} item(s); {len(empty)} had no readable text; {len(failed)} failed; {max(0, len(todo) - len(batch))} still waiting",
                      "read": done, "no_text": empty, "failed": failed, "waiting": max(0, len(todo) - len(batch))}))

if __name__ == "__main__":
    main()
