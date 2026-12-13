"""API for the tax-exempt status workflow (datastore/bizflow.py): what the last check of a Business saw, and check it now."""
from datastore import bizflow, store
from . import _db
from .. import who

def register(routes, ctx):
    def get(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            return 200, {"state": bizflow.state(con, m.group(1)) if con.execute("SELECT 1 FROM sqlite_master WHERE name='business_workflow'").fetchone() else None}
        finally:
            con.close()

    def post(ctx, m, body, q=None):
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot run checks"}
        con = store.connect(_db.path(ctx))
        try:
            try:
                rep = bizflow.run(con, ctx.case_dir, m.group(1), actor=who.name(), manual=True)
            except (ValueError, RuntimeError) as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"state": bizflow.state(con, m.group(1)), "proposed": rep["proposed"], "changed": rep["changed"]}
        finally:
            con.close()

    routes.add("GET", r"/api/entities/([0-9a-f-]{36})/exempt", get)
    routes.add("POST", r"/api/entities/([0-9a-f-]{36})/exempt", post)
