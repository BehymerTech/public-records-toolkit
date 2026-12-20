"""API: browse the case's evidence and deliverable folders and download files (one, or a selection as a zip).

Only folders listed as browse roots are reachable: config/browse.yaml (`roots: [investigation, deliverables]`) or, when that file is absent,
whichever of evidence, investigation, deliverables, photos and mail exist in the case folder. Config, run history, the datastore and
hidden files are never offered. Paths are resolved and must stay inside a root. Files that a browser could run (HTML, SVG, scripts) are
always sent as downloads, never shown in the page.
"""
import io
import mimetypes
import time
import zipfile
from pathlib import Path
import yaml
from . import _db
from ..responses import MEDIA_TYPES, Raw, RawFile

DEFAULT_ROOTS = ("evidence", "investigation", "deliverables", "photos", "mail")
MAX_ZIP = 300 * 1024 * 1024
INLINE = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".txt", ".md", ".csv", ".json", ".mp4", ".mp3", ".wav", ".m4a", ".webm"}

def roots(case_dir):
    case = Path(case_dir).resolve()
    p = case / "config" / "browse.yaml"
    names = None
    if p.exists():
        try:
            names = [str(x) for x in ((yaml.safe_load(p.read_text()) or {}).get("roots") or [])]
        except yaml.YAMLError:
            names = None
    names = names if names is not None else [n for n in DEFAULT_ROOTS if (case / n).is_dir()]
    out = []
    for n in names:
        r = (case / n).resolve()
        if r.is_dir() and (r == case or case in r.parents) and n not in ("config", "runs", "datastore"):
            out.append(r)
    return out

def resolve(case_dir, rel):
    """(root, path) for a path relative to the case folder, or None when it is outside every root or hidden."""
    case = Path(case_dir).resolve()
    rel = (rel or "").strip().strip("/")
    if not rel or ".." in rel.split("/") or "\\" in rel or "\x00" in rel:
        return None
    p = (case / rel).resolve()
    for r in roots(case):
        if p == r or r in p.parents:
            if any(part.startswith(".") for part in p.relative_to(case).parts):
                return None
            return r, p
    return None

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        rel = (q or {}).get("path", "")
        case = Path(ctx.case_dir).resolve()
        if not rel:
            return 200, {"path": "", "parent": None, "entries": [{"name": r.relative_to(case).as_posix(), "dir": True, "size": 0, "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(r.stat().st_mtime))} for r in roots(case)]}
        hit = resolve(case, rel)
        if hit is None or not hit[1].is_dir():
            return 404, {"error": "no such folder"}
        root, d = hit
        entries = []
        for e in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if e.name.startswith("."):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            entries.append({"name": e.name, "dir": e.is_dir(), "size": 0 if e.is_dir() else st.st_size, "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
        parent = None if d == root else d.parent.relative_to(case).as_posix()
        return 200, {"path": d.relative_to(case).as_posix(), "parent": parent if parent is not None else "", "entries": entries[:5000], "truncated": len(entries) > 5000}

    def raw(ctx, m, body, q=None):
        hit = resolve(ctx.case_dir, (q or {}).get("path", ""))
        if hit is None or not hit[1].is_file():
            return 404, {"error": "no such file"}
        p = hit[1]
        name = p.name.replace('"', "")
        if p.suffix.lower() in MEDIA_TYPES and (q or {}).get("download") != "1":     # audio and video: streamed so a player can seek
            return 200, RawFile(p, MEDIA_TYPES[p.suffix.lower()], {"Content-Disposition": f'inline; filename="{name}"'})
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        inline = p.suffix.lower() in INLINE and (q or {}).get("download") != "1"
        name = p.name.replace('"', "")
        data = p.read_bytes()
        hdr = {"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{name}"', "X-Content-Type-Options": "nosniff",
               "Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "private, max-age=300"}
        if (q or {}).get("preview") == "1" and p.suffix.lower() == ".pdf" and inline and data[:5] == b"%PDF-":
            del hdr["Content-Security-Policy"]                      # the browser's PDF viewer will not start in a sandboxed response; only real PDFs get this
        return 200, Raw(data, ctype if inline else "application/octet-stream", hdr)

    def zipped(ctx, m, body, q=None):
        paths = [str(x) for x in ((body or {}).get("paths") or [])][:200]
        if not paths:
            return 400, {"error": "choose at least one file or folder"}
        case = Path(ctx.case_dir).resolve()
        files, total, seen = [], 0, set()
        for rel in paths:
            hit = resolve(case, rel)
            if hit is None or not hit[1].exists():
                return 400, {"error": f"not available: {rel}"}
            targets = [hit[1]] if hit[1].is_file() else [f for f in hit[1].rglob("*") if f.is_file()]
            for f in targets:
                if any(part.startswith(".") for part in f.relative_to(case).parts) or (f.resolve() != f and case not in f.resolve().parents):
                    continue
                if f in seen:                                  # a folder and a file inside it were both chosen
                    continue
                seen.add(f); files.append(f); total += f.stat().st_size
            if total > MAX_ZIP:
                return 400, {"error": f"the selection is larger than {MAX_ZIP // 1048576} MB; choose fewer folders"}
        if not files:
            return 400, {"error": "nothing to download in that selection"}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for f in files:
                z.write(f, f.relative_to(case).as_posix())
        name = (Path(paths[0]).name if len(paths) == 1 else "selection") + time.strftime("-%Y%m%d-%H%M") + ".zip"
        return 200, Raw(buf.getvalue(), "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})

    routes.add("GET", r"/api/files", listing)
    routes.add("GET", r"/api/files/raw", raw)
    routes.add("POST", r"/api/files/zip", zipped)
