"""API for the tax-exempt status workflow (datastore/bizflow.py): what the last check of a Business saw, and check it now."""
from datastore import bizflow, store
from . import _db
from .. import who

def register(routes, ctx):
    def get(ctx, m, body, q=None):
        con = _db.ro(ctx)              # (read-only: bizflow.state/candidates only read once the tables exist)
        try:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE name='business_workflow'").fetchone():
                return 200, {"state": None, "candidates": []}
            cands = bizflow.candidates(con, m.group(1)) if con.execute("SELECT 1 FROM sqlite_master WHERE name='business_candidates'").fetchone() else []
            nm = con.execute("SELECT name FROM entities WHERE id=?", (m.group(1),)).fetchone()
            return 200, {"state": bizflow.state(con, m.group(1)), "candidates": cands, "name": nm[0] if nm else ""}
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

    def choose(ctx, m, body, q=None):
        """A person says which record an IRS list row belongs to: {choice: same|other|unrelated, target: business id, create_name: name for a new business}."""
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot change the case"}
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                rep = bizflow.choose(con, ctx.case_dir, m.group(1), str(b.get("choice") or ""), str(b.get("target") or ""), str(b.get("create_name") or ""), who.name())
            except (ValueError, RuntimeError) as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            store.rebuild_search(con)
            return 200, {"status": rep["status"], "target_entity_id": rep["target_entity_id"], "proposed": (rep["check"] or {}).get("proposed", 0),
                         "action_id": (rep["check"] or {}).get("action_id", "")}
        finally:
            con.close()

    routes.add("POST", r"/api/exempt/candidates/([0-9a-f-]{36})", choose)
    routes.add("GET", r"/api/entities/([0-9a-f-]{36})/exempt", get)
    routes.add("POST", r"/api/entities/([0-9a-f-]{36})/exempt", post)
