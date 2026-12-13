"""API for Settings > Logs: the toolkit's log files, read-only, newest lines last. Sources are fixed names (never a path from the request)."""
from pathlib import Path
from datastore import browsersvc, users
from .. import who

def register(routes, ctx):
    def sources():
        c = Path(ctx.case_dir)
        return {"browser": ("Browser service (sign-ins, builds, crawls)", browsersvc.log_path(c)), "pipeline": ("Dropbox pipeline (every file step)", c / "runs" / "pipeline.jsonl"),
                "runs": ("Connector runs", c / "runs" / "runs.jsonl")}

    def denied():
        u = who.user()
        return None if (u is None and not users.count(ctx.case_dir)) or (u and u["role"] in ("admin", "investigator")) else (403, {"error": "viewers cannot read the logs"})

    def listing(ctx_, m, body, q=None):
        return denied() or (200, {"sources": [{"id": k, "label": l, "size": p.stat().st_size if p.exists() else 0} for k, (l, p) in sources().items()]})

    def read(ctx_, m, body, q=None):
        d = denied()
        if d:
            return d
        src = sources().get(m.group(1))
        if src is None:
            return 404, {"error": "no such log"}
        try:
            n = max(10, min(2000, int((q or {}).get("lines", 300))))
        except ValueError:
            n = 300
        p = src[1]
        return 200, {"id": m.group(1), "label": src[0], "text": "\n".join(p.read_text(errors="replace").splitlines()[-n:]) if p.exists() else ""}

    routes.add("GET", r"/api/logs", listing)
    routes.add("GET", r"/api/logs/([a-z]+)", read)
