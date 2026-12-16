#!/usr/bin/env python3
"""Catalogue the case's own documents (reports, profiles, visualizations) so they can be listed, searched and opened.

  python3 -m datastore.documents <case folder>      loads what <case>/config/documents.yaml lists

documents:
  - glob: deliverables/*.md        # relative to the case folder; ** is allowed
    group: Reports                 # optional label shown in the page and usable as a filter
  - glob: deliverables/*.html
    group: Visualizations

Title is the first Markdown heading or the HTML <title>, else the file name. Markdown and text are stored for search; HTML is
stored with tags removed. Files over 20 MB are skipped; reloading updates in place and removes entries whose file is gone.
"""
import argparse, datetime, html, re, sys
from pathlib import Path

from . import layout, store

MAX_BYTES = 20 * 1024 * 1024
MAX_TEXT = 2 * 1024 * 1024
KIND = {".md": "md", ".markdown": "md", ".html": "html", ".htm": "html", ".pdf": "pdf", ".txt": "text",
        ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image", ".webp": "image", ".svg": "image"}

def kind_of(p):
    return KIND.get(Path(p).suffix.lower(), "other")

def title_and_text(path, kind):
    if kind not in ("md", "html", "text"):
        return Path(path).stem.replace("-", " ").replace("_", " "), None
    raw = Path(path).read_text(errors="replace")[:MAX_TEXT]
    if kind == "html":
        m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
        title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""
        body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
        text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))).strip()
    else:
        m = re.search(r"^#\s+(.+)$", raw, re.M)
        title, text = (m.group(1).strip() if m else ""), raw
    return title or Path(path).stem.replace("-", " ").replace("_", " "), text

def load(con, case_dir, entries):
    case_dir = Path(case_dir).resolve()
    seen, now = set(), datetime.datetime.now().isoformat(timespec="seconds")
    for e in entries:
        for p in sorted(case_dir.glob(str(e.get("glob", "")))):
            rp = p.resolve()
            if not p.is_file() or case_dir not in rp.parents or p.stat().st_size > MAX_BYTES:
                continue
            rel, kind = rp.relative_to(case_dir).as_posix(), kind_of(p)
            title, text = title_and_text(rp, kind)
            seen.add(rel)
            con.execute("""INSERT INTO documents(id,path,title,grp,kind,size_bytes,modified,text,loaded_at) VALUES (?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(path) DO UPDATE SET title=excluded.title, grp=excluded.grp, kind=excluded.kind, size_bytes=excluded.size_bytes,
                           modified=excluded.modified, text=excluded.text, loaded_at=excluded.loaded_at""",
                        (store.new_id(), rel, title[:300], str(e.get("group", ""))[:60], kind, p.stat().st_size,
                         datetime.datetime.fromtimestamp(p.stat().st_mtime).date().isoformat(), text, now))
    gone = [r[0] for r in con.execute("SELECT path FROM documents") if r[0] not in seen]
    for g in gone:
        con.execute("DELETE FROM documents WHERE path=?", (g,))
    con.commit()
    return len(seen), len(gone)

def load_config(con, case_dir):
    import yaml
    cfg = Path(case_dir) / "config" / "documents.yaml"
    if not cfg.exists():
        return 0, 0
    return load(con, case_dir, (yaml.safe_load(cfg.read_text()) or {}).get("documents") or [])

_last = {}          # case folder -> (time of the last check, signature of the files then)

def _signature(case_dir):
    import yaml
    cfg = Path(case_dir) / "config" / "documents.yaml"
    if not cfg.exists():
        return None
    sig = [("cfg", cfg.stat().st_mtime_ns)]
    for e in (yaml.safe_load(cfg.read_text()) or {}).get("documents") or []:
        for p in sorted(Path(case_dir).glob(str(e.get("glob", "")))):
            if p.is_file():
                st = p.stat()
                sig.append((p.as_posix(), st.st_mtime_ns, st.st_size))
    return hash(tuple(sig))

def refresh(con_factory, case_dir, min_interval=15):
    """Reload the catalogue when a listed file was added, changed or removed since the last check.
    Checks at most once every min_interval seconds per case; con_factory opens a writable connection only when a reload is needed.
    Returns True when it reloaded."""
    import time
    key = str(Path(case_dir).resolve())
    now = time.monotonic()
    t, old = _last.get(key, (None, None))
    if t is not None and now - t < min_interval:
        return False
    sig = _signature(case_dir)
    _last[key] = (now, sig)
    if sig is None or (old is not None and sig == old):
        return False
    con = con_factory()
    if con is None:
        return False
    try:
        load_config(con, case_dir)
    finally:
        con.close()
    return True

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("case_dir")
    a = ap.parse_args()
    con = store.connect(layout.db_path(a.case_dir))
    n, gone = load_config(con, a.case_dir)
    print(f"{n} documents loaded, {gone} removed")
