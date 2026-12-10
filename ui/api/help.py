"""API for the Help page: Markdown pages from the repository, served raw and rendered in the browser.

The list of pages is docs/help/index.json (see docs/help/README.md for how to add one); the README is always first. Only files named in
the index, and only .md files inside the repository, are ever served. Screenshots used by the README are served from docs/screenshots."""
import json, re
from pathlib import Path
from ui.responses import Raw

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "docs" / "help" / "index.json"
README = {"id": "readme", "title": "Overview (the README)", "path": "README.md", "group": "Start here", "summary": "What the toolkit is, how to start, how it fits together."}

def pages():
    try:
        extra = json.loads(INDEX.read_text())
    except (OSError, ValueError):
        extra = []
    out = [README]
    for p in extra:
        if isinstance(p, dict) and re.fullmatch(r"[a-z0-9-]+", str(p.get("id", ""))) and str(p.get("path", "")).endswith(".md") and p["id"] != "readme":
            out.append({k: str(p.get(k, "")) for k in ("id", "title", "path", "group", "summary")})
    return out

def file_for(page):
    f = (ROOT / page["path"]).resolve()
    if ROOT not in f.parents or f.suffix != ".md" or not f.is_file():
        return None
    return f

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        return 200, [{**p, "available": file_for(p) is not None} for p in pages()]

    def page(ctx, m, body, q=None):
        p = next((x for x in pages() if x["id"] == m.group(1)), None)
        f = p and file_for(p)
        if not f:
            return 404, {"error": "no such help page"}
        return 200, {**p, "markdown": f.read_text(encoding="utf-8")}

    def asset(ctx, m, body, q=None):
        f = ROOT / "docs" / "screenshots" / m.group(1)
        if not f.is_file():
            return 404, {"error": "no such image"}
        return 200, Raw(f.read_bytes(), "image/png")

    routes.add("GET", r"/api/help", listing)
    routes.add("GET", r"/api/help/([a-z0-9-]+)", page)
    routes.add("GET", r"/api/help-image/([A-Za-z0-9._-]+\.png)", asset)
