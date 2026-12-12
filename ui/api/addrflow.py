"""API for the address enrichment workflow (datastore/addrflow.py): run it on an Address and read the last run."""
from datastore import addrflow, store
from . import _db
from .. import who

def register(routes, ctx):
    def get(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            return 200, {"state": addrflow.state(con, m.group(1))}
        finally:
            con.close()

    def post(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            try:
                rep = addrflow.run(con, ctx.case_dir, m.group(1), actor=who.name(), manual=True)
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"state": addrflow.state(con, m.group(1)), "proposed": rep["proposed"]}
        finally:
            con.close()

    routes.add("GET", r"/api/entities/([0-9a-f-]{36})/address-workflow", get)
    routes.add("POST", r"/api/entities/([0-9a-f-]{36})/address-workflow", post)
