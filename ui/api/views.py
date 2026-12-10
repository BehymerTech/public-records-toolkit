"""API for the Views registry: dashboards and tools to open from the Dashboard page, read from <case>/config/views.yaml.

views:
  - id: staff-explorer
    title: Staff Explorer
    description: Search and chart the case files
    type: embed            # embed (shown inside this UI) | link (opens in a new tab)
    url: "http://{host}:8765/"     # {host} becomes the name or address you used to reach this UI
"""
import re
import yaml

ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
TYPES = ("embed", "link")

def load_views(case_dir):
    p = case_dir / "config" / "views.yaml"
    if not p.exists():
        return []
    raw = (yaml.safe_load(p.read_text()) or {}).get("views") or []
    out = []
    for v in raw:
        if not isinstance(v, dict) or not ID.match(str(v.get("id", ""))) or v.get("type") not in TYPES:
            continue
        url = str(v.get("url", ""))
        if not re.match(r"^https?://", url):          # no javascript:, data: or file: URLs
            continue
        out.append({"id": v["id"], "title": str(v.get("title") or v["id"]), "description": str(v.get("description") or ""), "type": v["type"], "url": url})
    return out

def register(routes, ctx):
    routes.add("GET", r"/api/views", lambda ctx, m, body, q=None: (200, load_views(ctx.case_dir)))
