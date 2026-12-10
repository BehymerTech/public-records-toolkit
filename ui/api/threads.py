"""API: import an email thread export (a folder of .eml files or one .mbox) that sits inside the case folder into action histories.
Only paths inside the case folder are read. See datastore/threads.py for the matching and classification rules."""
from pathlib import Path
from datastore import store, threads
from . import _db

def register(routes, ctx):
    def import_mail(ctx, m, body, q=None):
        b = body or {}
        rel = str(b.get("path", "")).strip()
        if not rel or len(rel) > 300:
            return 400, {"error": "path is required (a folder or file inside the case folder, such as mail/request-1)"}
        case = Path(ctx.case_dir).resolve()
        target = (case / rel).resolve()
        if case != target and case not in target.parents:
            return 400, {"error": "path must be inside the case folder"}
        if not target.exists():
            return 404, {"error": "no such file or folder in the case"}
        me = [a.strip() for a in str(b.get("me", "")).replace(";", ",").split(",") if a.strip()][:10]
        con = store.connect(_db.path(ctx))
        try:
            return 200, threads.import_path(con, target, (b.get("action_ref") or None), me, bool(b.get("dry_run")))
        except ValueError as e:
            return 400, {"error": str(e)}
        finally:
            con.close()

    routes.add("POST", r"/api/threads/import", import_mail)
