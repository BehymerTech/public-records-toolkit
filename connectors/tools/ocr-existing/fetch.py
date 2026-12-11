#!/usr/bin/env python3
"""Read evidence that was saved without text. stdin: {"case_dir", "limit"?, "redo"?, "dpi"?}; stdout: a JSON summary.
For each evidence item with an original PDF or image and little or no text, runs the toolkit's tool-pdf-ocr on every such original and records the result.
A newer item (originals only; its record is in the database) gets the text added to the database and a "text-added" line in its chain of custody. An older item
(with manifest.csv) gets <item>/text/<original name>.txt, a manifest line with its SHA-256 and a line in chain-of-custody.md, and is re-indexed.
Items already tried are listed in <case>/config/state/ocr-existing.json so an image with no readable text is not retried every run. Standard library only."""
import csv, datetime as dt, hashlib, io, json, re, subprocess, sys, tempfile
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
    return sum(len(re.sub(r"^\s*DOC ID\s*-*>?\s*\d+\s*$", "", p.read_text(errors="replace"), flags=re.M | re.I).strip()) for p in files)

def db_text_chars(con, ev):
    rows = con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role='text' AND text_md IS NOT NULL", (ev,)).fetchall()
    return sum(len(re.sub(r"^\s*DOC ID\s*-*>?\s*\d+\s*$", "", r[0], flags=re.M | re.I).strip()) for r in rows)

def list_in_manifest(mf, d, wrote):
    """Add the new text files, and the custody log's new hash, to a manifest in whatever layout it uses: header columns with file (or path) and
    sha256, or sha256sum lines ('<hash> *<name>'). Other columns stay blank."""
    lines = [l for l in mf.read_text().splitlines() if l.strip()]
    head = [c.strip() for c in lines[0].split(",")] if lines else []
    key = "file" if "file" in head else "path" if "path" in head else ""
    if key and "sha256" in head:
        rows = list(csv.reader(lines[1:]))
        fi, hi = head.index(key), head.index("sha256")
        for r in rows:
            if len(r) > hi and r[fi] == "chain-of-custody.md":
                r[hi] = sha(d / "chain-of-custody.md")                   # the custody log grew; its listed hash follows
        have = {r[fi] for r in rows if len(r) > fi}
        for o in wrote:
            if f"text/{o.name}" not in have:
                r = [""] * len(head); r[fi] = f"text/{o.name}"; r[hi] = sha(o)
                if "downloaded_as" in head:
                    r[head.index("downloaded_as")] = r[fi]
                rows.append(r)
        buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n"); w.writerow(head); w.writerows(rows)
        mf.write_text(buf.getvalue())
    elif re.match(r"^[0-9a-f]{64} [ *]", lines[0] if lines else ""):
        out = [f"{sha(d / 'chain-of-custody.md')} *chain-of-custody.md" if l.endswith("chain-of-custody.md") else l for l in lines]
        out += [f"{sha(o)} *text/{o.name}" for o in wrote if not any(l.endswith(f"text/{o.name}") for l in out)]
        mf.write_text("\n".join(out) + "\n")
    else:
        raise ValueError("manifest layout not recognised")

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
    dbcon = store.connect(case / "datastore" / "case.db")
    for d in sorted(items.glob("EV-*")):
        ev = d.name[:7]
        newer = not (d / "manifest.csv").exists() and not (d / "source.json").exists()
        if (ev in state or (db_text_chars(dbcon, ev) if newer else text_chars(d)) >= MIN_CHARS) and ev not in redo:
            continue
        if newer and originals(d):
            todo.append((ev, d))
        elif originals(d) and (d / "manifest.csv").exists():
            first = (d / "manifest.csv").read_text().splitlines()[:1]
            head = [c.strip() for c in first[0].split(",")] if first else []
            if ("sha256" in head and ("file" in head or "path" in head)) or re.match(r"^[0-9a-f]{64} [ *]", first[0] if first else ""):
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
                    name = f"{src.stem[:80]}-ocr.txt"
                    if (d / "manifest.csv").exists() or (d / "source.json").exists():
                        (d / "text").mkdir(exist_ok=True)
                        out = d / "text" / name
                        out.write_text(body)
                        wrote.append(out)
                    else:                                                   # a newer item: the text goes to the database only
                        ingest.add_text(dbcon, case, ev, name, body, tool="tool-ocr-existing", original=src.name, note="read by OCR; the original was not changed; OCR can contain errors")
                        dbcon.commit(); store.rebuild_search(dbcon)
                        wrote.append(Path(name))
        if wrote and not (d / "manifest.csv").exists() and not (d / "source.json").exists():
            done.append(ev)
        elif wrote:
            with open(d / "chain-of-custody.md", "a") as cc:
                cc.write(f"\n{today}: text read from the original by OCR (tool-ocr-existing) and added as {', '.join('text/' + o.name for o in wrote)}; the original was not changed. OCR can contain errors.\n")
            list_in_manifest(d / "manifest.csv", d, wrote)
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
