"""API for Workflows > Board watch (datastore/boardwatch.py): watches, the case's saved name searches, each watch's meetings and mentions, and
its schedule (a saved run of the board-watch job). Runs themselves start through /api/runs."""
from datastore import boardwatch, store
from runner import config
from . import _db
from .. import who

JOB = "tool-board-watch"

def _schedule(ctx, name):
    try:
        c = config.load(ctx.case_dir, f"board-watch-{name}")
        return c["schedule"] if c["connector"] == JOB else ""
    except (FileNotFoundError, config.ConfigError):
        return ""

def register(routes, ctx):
    def rw(fn):
        con = store.connect(_db.path(ctx))
        try:
            try:
                out = fn(con)
            except LookupError as e:
                con.rollback()
                return 404, {"error": str(e)}
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, out
        finally:
            con.close()

    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            ws = boardwatch.watches(con)
            for w in ws:
                w["schedule"] = _schedule(ctx, w["name"]) or "manual"
            return 200, {"watches": ws, "terms": boardwatch.terms(con) if con is not None else []}
        finally:
            if con is not None:
                con.close()

    def create(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: {"id": boardwatch.create(con, str(b.get("name", "")), str(b.get("platform", "")), str(b.get("site", "")), str(b.get("committee", "")).strip(),
                                                       str(b.get("start", "")).strip(), str(b.get("title", "")).strip(), who.name()), "name": boardwatch.slug(str(b.get("name", "")))})

    def add_term(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: {"id": boardwatch.save_term(con, str(b.get("term", "")), str(b.get("kind", "name")), str(b.get("note", "")).strip()[:300])})

    def put_term(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: boardwatch.set_term(con, m.group(1), active=b.get("active"), note=b.get("note")) or {"ok": True})

    def del_term(ctx, m, body, q=None):
        return rw(lambda con: boardwatch.delete_term(con, m.group(1)) or {"ok": True})

    def detail(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            w = boardwatch.get(con, m.group(1)) if boardwatch._ready(con) else None
            if w is None:
                return 404, {"error": "no such watch"}
            ref = con.execute("SELECT ref FROM actions WHERE id=?", (w["action_id"],)).fetchone()
            w["task"] = ref[0] if ref else ""
            w["schedule"] = _schedule(ctx, w["name"]) or "manual"
            return 200, {"watch": w, "meetings": boardwatch.meetings(con, w["id"]), "hits": boardwatch.hits(con, w["id"]), "terms": boardwatch.terms(con, active_only=True)}
        finally:
            if con is not None:
                con.close()

    def schedule(ctx, m, body, q=None):
        sched = str((body or {}).get("schedule", "manual"))
        con = _db.ro(ctx)
        try:
            w = boardwatch.get(con, m.group(1)) if boardwatch._ready(con) else None
        finally:
            if con is not None:
                con.close()
        if w is None:
            return 404, {"error": "no such watch"}
        try:
            c = config.save(ctx.case_dir, config.discover(ctx.connectors_dir), f"board-watch-{w['name']}", JOB, {"watch": w["name"]}, sched)
        except config.ConfigError as e:
            return 400, {"error": str(e)}
        return 200, {"schedule": c["schedule"]}

    def remove(ctx, m, body, q=None):
        return rw(lambda con: boardwatch.remove(con, m.group(1), who.name()) or {"ok": True})

    routes.add("GET", r"/api/boardwatch", listing)
    routes.add("POST", r"/api/boardwatch", create)
    routes.add("POST", r"/api/boardwatch/terms", add_term)
    routes.add("PUT", r"/api/boardwatch/terms/([0-9a-f-]{36})", put_term)
    routes.add("DELETE", r"/api/boardwatch/terms/([0-9a-f-]{36})", del_term)
    routes.add("GET", r"/api/boardwatch/([a-z0-9-]{1,40})", detail)
    routes.add("PUT", r"/api/boardwatch/([a-z0-9-]{1,40})/schedule", schedule)
    routes.add("DELETE", r"/api/boardwatch/([a-z0-9-]{1,40})", remove)
