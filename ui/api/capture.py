"""API for the web capture workflow (datastore/capture.py): a record's capture history and the address to suggest. Capturing itself runs as the tool-web-capture
connector through /api/runs (so it shows on the Connectors page and in the run log); this module only reads."""
from datastore import capture
from . import _db

def register(routes, ctx):
    def for_entity(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            r = con.execute("SELECT name, type FROM entities WHERE id=?", (m.group(1),)).fetchone()
            if r is None:
                return 404, {"error": "no such record"}
            suggest = [x[0] for x in con.execute("SELECT value FROM facts WHERE entity_id=? AND field IN ('profile_url','website','url') AND value LIKE 'http%' ORDER BY rowid", (m.group(1),))]
            return 200, {"captures": capture.history(con, entity_id=m.group(1)), "suggest": suggest[:5], "browser": bool(capture.browser())}
        finally:
            con.close()

    def recent(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            return 200, {"captures": capture.history(con, url=(q or {}).get("url", ""), limit=50), "browser": bool(capture.browser())}
        finally:
            con.close()

    routes.add("GET", r"/api/entities/([0-9a-f-]{36})/captures", for_entity)
    routes.add("GET", r"/api/captures", recent)
