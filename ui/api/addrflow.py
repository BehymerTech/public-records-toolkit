"""API for the address enrichment workflow (datastore/addrflow.py): run it on an Address, read the last run and how fresh each county source is, set the county by
hand, turn automatic runs on or off, build a county index, and (on a person or business) look up the parcels the county list shows them owning."""
from datastore import addrflow, parcels, store
from . import _db
from .. import who

def register(routes, ctx):
    def get(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            return 200, {"state": addrflow.state(con, m.group(1), ctx.case_dir)}
        finally:
            con.close()

    def post(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                if b.get("county"):
                    addrflow.set_county(con, m.group(1), str(b["county"]), who.name())
                rep = addrflow.run(con, ctx.case_dir, m.group(1), actor=who.name(), manual=True)
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"state": addrflow.state(con, m.group(1), ctx.case_dir), "proposed": rep["proposed"]}
        finally:
            con.close()

    def settings_get(ctx, m, body, q=None):
        return 200, dict(addrflow.settings(ctx.case_dir), sources=parcels.freshness(ctx.case_dir))

    def settings_put(ctx, m, body, q=None):
        return 200, dict(addrflow.set_automatic(ctx.case_dir, bool((body or {}).get("automatic", True))), sources=parcels.freshness(ctx.case_dir))

    def build(ctx, m, body, q=None):
        sid = str((body or {}).get("id", ""))
        spec = next((s for s in parcels.load_sources(ctx.case_dir) if s["id"] == sid), None)
        if spec is None or spec.get("type", "csv") != "csv":
            return 400, {"error": "choose a file source from config/county-sources.yaml"}
        try:
            r = parcels.build(ctx.case_dir, spec=spec)
        except (FileNotFoundError, ValueError) as e:
            return 400, {"error": str(e)}
        return 200, {"rows": r["rows"], "sources": parcels.freshness(ctx.case_dir)}

    def owned(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            r = con.execute("SELECT name, type FROM entities WHERE id=?", (m.group(1),)).fetchone()
            if r is None or r[1] not in ("Person", "Business"):
                return 400, {"error": "only a person or a business has parcels to look up"}
            if r[1] == "Person" and len(r[0].split()) < 2:
                return 200, {"rows": [], "note": "a one-word name would match too many owners"}
            states = {s["id"]: s.get("state", "") for s in parcels.load_sources(ctx.case_dir)}
            rows = [dict(p, state=states.get(p["source"], "")) for p in parcels.owned_by(ctx.case_dir, r[0])]
            return 200, {"rows": rows, "name": r[0]}
        finally:
            con.close()

    routes.add("GET", r"/api/entities/([0-9a-f-]{36})/address-workflow", get)
    routes.add("POST", r"/api/entities/([0-9a-f-]{36})/address-workflow", post)
    routes.add("GET", r"/api/entities/([0-9a-f-]{36})/parcels", owned)
    routes.add("GET", r"/api/address-workflow/settings", settings_get)
    routes.add("PUT", r"/api/address-workflow/settings", settings_put)
    routes.add("POST", r"/api/address-workflow/build", build)
