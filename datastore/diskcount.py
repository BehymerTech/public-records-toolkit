"""Count what a case holds on disk, for the live part of Help > Sources and methods.

The database knows the registered evidence items; this also counts the evidence folder's other collections (cached board
records, bulk downloads, lookups) and the pages of every PDF. Each top-level folder under the evidence folder
(items, and anything beside it) gets its own line: files, bytes, PDFs and PDF pages. Extracted-text folders named
"text" are left out of the PDF and page counts but their bytes are included.

PDF page counts are cached by path, size and modification time in datastore/.pdf-pages.json, so a recount only opens new
or changed PDFs. The result is written to datastore/disk-count.json. Standard library, plus PyMuPDF when it is installed
(without it, pages are reported as unknown)."""
import datetime as dt, json, os, threading, time
from pathlib import Path
from . import layout

EVERY = 1800            # seconds between background recounts

def evidence_root(case_dir):
    return layout.evidence_items_dir(case_dir).parent

def _out(case_dir):
    return Path(case_dir) / "datastore" / "disk-count.json"

def count(case_dir):
    case_dir = Path(case_dir)
    root = evidence_root(case_dir)
    cache_path = case_dir / "datastore" / ".pdf-pages.json"
    try:
        cache = json.loads(cache_path.read_text())
    except (OSError, ValueError):
        cache = {}
    try:
        import pymupdf
    except ImportError:
        pymupdf = None
    fresh, folders = {}, {}
    if root.is_dir():
        for top in sorted(root.iterdir()):
            c = dict(files=0, bytes=0, pdfs=0, pdf_pages=0)
            if top.is_file():
                c["files"], c["bytes"] = 1, top.stat().st_size
                folders[top.name] = c
                continue
            for dp, dn, fn in os.walk(top):
                derived = "text" in Path(dp).relative_to(top).parts
                for f in fn:
                    p = Path(dp) / f
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    c["files"] += 1; c["bytes"] += st.st_size
                    if derived or p.suffix.lower() != ".pdf":
                        continue
                    c["pdfs"] += 1
                    key = f"{p.relative_to(case_dir).as_posix()}|{st.st_size}|{int(st.st_mtime)}"
                    n = cache.get(key)
                    if n is None and pymupdf is not None:
                        try:
                            with pymupdf.open(p) as doc:
                                n = doc.page_count
                        except Exception:
                            n = 0
                    if n is not None:
                        fresh[key] = n; c["pdf_pages"] += n
            folders[top.name] = c
    total = {k: sum(f[k] for f in folders.values()) for k in ("files", "bytes", "pdfs", "pdf_pages")}
    out = {"root": root.relative_to(case_dir).as_posix() if root.is_dir() else "", "folders": folders, "total": total,
           "pages_known": pymupdf is not None, "counted": dt.datetime.now().isoformat(timespec="minutes")}
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(fresh))
        _out(case_dir).write_text(json.dumps(out, indent=1))
    except OSError:
        pass
    return out

def last(case_dir):
    """The most recent count, or None before the first one finishes."""
    try:
        return json.loads(_out(case_dir).read_text())
    except (OSError, ValueError):
        return None

_started = set()
_lock = threading.Lock()

def start(case_dir, every=EVERY):
    """Recount now and every `every` seconds in a background thread (once per case per process)."""
    key = str(Path(case_dir).resolve())
    with _lock:
        if key in _started:
            return
        _started.add(key)
    def loop():
        while True:
            try:
                count(case_dir)
            except Exception as e:                      # a failed count must never stop the server
                print(f"disk count failed: {e}", flush=True)
            time.sleep(every)
    threading.Thread(target=loop, name="diskcount", daemon=True).start()
