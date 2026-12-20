"""Give every evidence original its searchable text. Standard library only (plus pdftotext and tesseract through tool-pdf-ocr for PDFs and images).

An original counts as read when the item holds text for it: its own stored text, a text file named after it (text/<stem>...), or, for an item with a
single original (older items keep it as text_extract.txt or original.*), any text of MIN_CHARS or more. Everything else is unread and is read here:
  PDFs and images     tool-pdf-ocr (the text layer, then OCR for pages without one)
  Word, Excel, PowerPoint, OpenDocument, legacy Office, email, HTML, CSV, plain text   datastore/doctext.py (email through datastore/mail.py)
  JSON, XML, VTT, logs, scripts   as text
  .wacz web captures   the page text the capture recorded
  .zip                 the list of what is inside, then the text of each document inside it
Recordings are left to tool-transcribe-existing. The original is never changed. A newer item (its record is in the database) gets the text in the
database with a "text-added" custody event; an older item (with source.json or manifest.csv) gets <item>/text/<name>.txt, a manifest line with its
SHA-256 and a line in chain-of-custody.md, and the same text row in the database. The search index is rebuilt by the caller (once, after a batch)."""
import csv, datetime as dt, hashlib, io, json, re, subprocess, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_CHARS = 200
OCR = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".webp"}
MEDIA = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac", ".weba", ".mp4", ".m4v", ".mov", ".webm", ".ogv", ".mkv", ".avi", ".3gp", ".amr"}
PLAIN = {".json", ".jsonl", ".xml", ".vtt", ".srt", ".log", ".py", ".js", ".yaml", ".yml", ".ini", ".cfg", ".sql", ".rtf.txt"}
SKIP_NAMES = {"manifest.csv", "chain-of-custody.md", "content.md", "source.json", "text_extract.txt", "REMOVED.json"}
ZIP_MAX_MEMBERS, ZIP_MAX_BYTES = 200, 50 * 1024 * 1024

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()

def _clean_len(t):
    return len(re.sub(r"^\s*DOC ID\s*-*>?\s*\d+\s*$", "", t or "", flags=re.M | re.I).strip())

def unread(con, case_dir):
    """[(ev_id, item folder Path, original Path)] for every original on disk with no text for it."""
    case = Path(case_dir)
    out = []
    items = {}
    for ev, path, role, n, tlen in con.execute("SELECT ev_id, path, role, size_bytes, COALESCE(length(text_md),0) FROM evidence_files"):
        items.setdefault(ev, []).append((path, role, tlen))
    folders = dict(con.execute("SELECT ev_id, folder FROM evidence"))
    for ev, files in sorted(items.items()):
        if ev not in folders:
            continue
        origs = [(p, t) for p, role, t in files if role == "original" and Path(p).name not in SKIP_NAMES]
        texts = [(Path(p).name.lower(), t) for p, role, t in files if role == "text"]
        total = sum(t for _, t in texts)
        for p, own in origs:
            src = case / p
            ext = src.suffix.lower()
            if own >= 20 or ext in MEDIA or not src.is_file():
                continue
            stem = src.stem.lower()
            if any(n.startswith(stem[:80]) and t >= 20 for n, t in texts):
                continue
            if (len(origs) == 1 or stem == "original") and total >= MIN_CHARS:
                continue
            out.append((ev, case / folders[ev], src))
    return out

def _zip_text(data, name):
    from . import doctext
    parts = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        parts.append(f"Contents of {name} ({len(infos)} file(s)):\n" + "\n".join(f"  {i.filename}  ({i.file_size:,} bytes)" for i in infos[:1000]))
        budget = ZIP_MAX_BYTES
        for i in infos[:ZIP_MAX_MEMBERS]:
            if i.file_size > budget or i.flag_bits & 0x1:              # too big for what is left, or encrypted
                continue
            budget -= i.file_size
            t, mode = doctext.text(z.read(i), i.filename)
            if not t.strip() and Path(i.filename).suffix.lower() in PLAIN:
                t = z.read(i).decode("utf-8", "replace")
            if t.strip():
                parts.append(f"\n===== {i.filename} =====\n{t}")
    return "\n".join(parts), "zip"

def _ocr(src, dpi=200):
    with tempfile.TemporaryDirectory() as tmp:
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "pdf-ocr",
                           input=json.dumps({"file": str(src), "work_dir": tmp, "dpi": dpi}), capture_output=True, text=True, timeout=3000)
        if p.returncode != 0:
            raise RuntimeError((p.stderr.strip() or p.stdout.strip())[:200])
        summ = {}
        if (Path(tmp) / "summary.json").exists():
            summ = json.loads((Path(tmp) / "summary.json").read_text())
        text = "\n".join(t.read_text(errors="replace") for t in sorted((Path(tmp) / "text").glob("*.txt")))
        ocr = summ.get("ocr_pages", 0)
        return text, ("pdf text layer" + (f" and OCR ({ocr} page(s))" if ocr else "")) if src.suffix.lower() == ".pdf" else "OCR"

MAGIC = ((b"%PDF-", ".pdf"), (b"\x89PNG", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF8", ".gif"), (b"II*\x00", ".tif"), (b"MM\x00*", ".tif"))

def sniffed(src):
    """The kind a file really is, by its first bytes, when its name has no extension or the wrong one (a PDF saved without '.pdf'); else ''."""
    with open(src, "rb") as f:
        head = f.read(8)
    return next((ext for magic, ext in MAGIC if head.startswith(magic)), "")

def extract(src, dpi=200):
    """(text, how) for one original file. Raises RuntimeError when a tool fails."""
    from . import doctext
    ext = src.suffix.lower()
    real = sniffed(src)
    if real and real != ext:                                         # read it as what it is, through a copy with the right name; the original stays as it is
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / (src.stem[:80] + real)
            tmp.write_bytes(src.read_bytes())
            return _ocr(tmp, dpi)
    if ext in OCR:
        return _ocr(src, dpi)
    if ext == ".wacz":
        from .browsersvc import wacz_text
        return wacz_text(src, limit=doctext.MAX_CHARS), "page text recorded in the web capture"
    data = src.read_bytes()
    if ext == ".zip":
        return _zip_text(data, src.name)
    t, mode = doctext.text(data, src.name)
    if not t.strip() and (ext in PLAIN or (mode == "unsupported" and b"\x00" not in data[:4000])):
        try:
            t, mode = data.decode("utf-8")[:doctext.MAX_CHARS], "plain text"
        except UnicodeDecodeError:
            t, mode = "", "unsupported"
    if ext in (".json", ".jsonl") and t.strip():
        mode = "JSON as text"
    return t, mode

def list_in_manifest(mf, d, wrote):
    """Add new text files, and the custody log's new hash, to a manifest in either layout it uses (columns file/path + sha256, or sha256sum lines)."""
    lines = [l for l in mf.read_text().splitlines() if l.strip()]
    head = [c.strip() for c in lines[0].split(",")] if lines else []
    key = "file" if "file" in head else "path" if "path" in head else ""
    if key and "sha256" in head:
        rows = list(csv.reader(lines[1:]))
        fi, hi = head.index(key), head.index("sha256")
        for r in rows:
            if len(r) > hi and r[fi] == "chain-of-custody.md" and (d / "chain-of-custody.md").exists():
                r[hi] = sha(d / "chain-of-custody.md")
        have = {r[fi] for r in rows if len(r) > fi}
        for o in wrote:
            if f"text/{o.name}" not in have:
                r = [""] * len(head); r[fi] = f"text/{o.name}"; r[hi] = sha(o)
                if "downloaded_as" in head:
                    r[head.index("downloaded_as")] = r[fi]
                rows.append(r)
        buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n"); w.writerow(head); w.writerows(rows)
        mf.write_text(buf.getvalue())
    elif lines and re.match(r"^[0-9a-f]{64} [ *]", lines[0]):
        out = [f"{sha(d / 'chain-of-custody.md')} *chain-of-custody.md" if l.endswith("chain-of-custody.md") and (d / "chain-of-custody.md").exists() else l for l in lines]
        out += [f"{sha(o)} *text/{o.name}" for o in wrote if not any(l.endswith(f"text/{o.name}") for l in out)]
        mf.write_text("\n".join(out) + "\n")
    else:
        raise ValueError("manifest layout not recognised")

def manifest_ok(mf):
    """True when a manifest is in a layout new rows can be added to (or there is none)."""
    if not mf.exists():
        return True
    first = mf.read_text().splitlines()[:1]
    head = [c.strip() for c in first[0].split(",")] if first else []
    return ("sha256" in head and ("file" in head or "path" in head)) or bool(re.match(r"^[0-9a-f]{64} [ *]", first[0] if first else ""))

def _name(d, con, ev, src):
    taken = {Path(p).name for (p,) in con.execute("SELECT path FROM evidence_files WHERE ev_id=? AND role='text'", (ev,))}
    taken |= {p.name for p in (d / "text").glob("*")} if (d / "text").is_dir() else set()
    base = src.stem[:80]
    for cand in (f"{base}.txt", f"{base}{src.suffix.lower().replace('.', '-')}.txt", f"{base}-text.txt"):
        if cand not in taken:
            return cand
    return f"{base}-{hashlib.sha256(src.name.encode()).hexdigest()[:6]}.txt"

def attach(con, case_dir, ev, d, src, text, how, tool="tool-ocr-existing"):
    """Store the text of one original. Returns the text file name."""
    from . import ingest, store
    name = _name(d, con, ev, src)
    older = (d / "manifest.csv").exists() or (d / "source.json").exists()
    note = f"text read from {src.name} ({how}); the original was not changed" + ("; OCR can contain errors" if "OCR" in how else "")
    if not older:
        ingest.add_text(con, case_dir, ev, name, text, tool=tool, original=src.name, note=note)
        con.commit()
        return name
    if not manifest_ok(d / "manifest.csv"):
        raise ValueError("the item's manifest.csv is in a layout this job does not know; nothing was added (add the text by hand)")
    (d / "text").mkdir(exist_ok=True)
    out = d / "text" / name
    out.write_text(text)
    with open(d / "chain-of-custody.md", "a") as cc:
        cc.write(f"\n{dt.date.today().isoformat()}: {note} ({tool}); added as text/{name}.\n")
    if (d / "manifest.csv").exists():
        list_in_manifest(d / "manifest.csv", d, [out])
    ingest.add_text(con, case_dir, ev, name, text, tool=tool, original=src.name, note=note)     # the same row a re-read of the folder would make
    con.commit()
    return name

def run(con, case_dir, limit=50, redo=(), state=None, dpi=200, log=lambda m: None):
    """Read up to `limit` unread originals. `state` ({"EV-nnnn/name": date}) records files tried without result, so they are not retried each run;
    `redo` (EV ids) tries those items' files again. Returns a summary dict."""
    state = {} if state is None else state
    redo = {x.upper() for x in redo}
    todo = [(ev, d, s) for ev, d, s in unread(con, case_dir) if f"{ev}/{s.name}" not in state or ev in redo]
    done, empty, failed = [], [], []
    for ev, d, src in todo[:limit]:
        key = f"{ev}/{src.name}"
        try:
            text, how = extract(src, dpi)
        except Exception as e:                                           # a broken file or a tool that failed: recorded, the run goes on
            failed.append(f"{key}: {type(e).__name__}: {str(e)[:150]}"); state[key] = dt.date.today().isoformat(); continue
        if _clean_len(text) < 20:
            empty.append(f"{key} ({how})"); state[key] = dt.date.today().isoformat(); continue
        try:
            name = attach(con, case_dir, ev, d, src, text, how)
        except ValueError as e:
            failed.append(f"{key}: {e}"); state[key] = dt.date.today().isoformat(); continue
        done.append(f"{key} -> text/{name} ({how}, {len(text):,} characters)")
        log(done[-1])
    return {"read": done, "no_text": empty, "failed": failed, "waiting": max(0, len(todo) - limit)}
