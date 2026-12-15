"""API for new records held for review (datastore/intake.py): the list, and keep or remove some of them."""
from datastore import intake, store
from . import _db
from .. import who

def register(routes, ctx):
    def get(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))      # (pending() tidies rows whose record was deleted elsewhere)
        try:
            rows = intake.pending(con)
            con.commit()
            return 200, {"rows": rows, **intake.summary(con)}
        finally:
            con.close()

    def post(ctx, m, body, q=None):
        """{ids: [entity id], decision: keep|remove}"""
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot change the case"}
        b = body or {}
        ids = [str(x) for x in (b.get("ids") or [])][:500]
        con = store.connect(_db.path(ctx))
        try:
            try:
                rep = intake.decide(con, ids, str(b.get("decision") or ""), who.name())
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            if rep["removed"]:
                store.rebuild_search(con)
            return 200, {**rep, **intake.summary(con)}
        finally:
            con.close()

    routes.add("GET", r"/api/new-records", get)
    routes.add("POST", r"/api/new-records", post)
