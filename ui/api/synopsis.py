"""API for the case synopsis on the Dashboard (datastore/synopsis.py): read it, save a new version, list earlier ones."""
from datastore import store, synopsis
from . import _db
from .. import who

def register(routes, ctx):
    def run(fn):
        def go(ctx, m, body, q=None):
            if not _db.path(ctx).exists():
                return 404, {"error": "no datastore in this case yet"}
            con = store.connect(_db.path(ctx))
            try:
                return fn(con, body if isinstance(body, dict) else {})
            finally:
                con.close()
        return go

    def save(con, b):
        try:
            r = synopsis.save(con, b.get("body"), b.get("version"), who.name())
            con.commit()
            return 200, r
        except synopsis.Conflict as e:
            return 409, {"error": str(e), "current": synopsis.current(con)}
        except ValueError as e:
            return 400, {"error": str(e)}

    routes.add("GET", r"/api/synopsis", run(lambda con, b: (200, synopsis.current(con))))
    routes.add("GET", r"/api/synopsis/history", run(lambda con, b: (200, synopsis.history(con))))
    routes.add("PUT", r"/api/synopsis", run(save))
