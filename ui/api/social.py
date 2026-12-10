"""API for social media handles (entities of type Social) and who owns them. See datastore/social.py."""
from datastore import social, store
from . import _db

def register(routes, ctx):
    def platforms(ctx, m, body, q=None):
        return 200, {"platforms": social.PLATFORMS, "statuses": list(social.STATUSES)}

    def create(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                eid, created = social.get_or_create(con, b.get("platform", ""), b.get("handle", ""), str(b.get("evidence", ""))[:200], str(b.get("note", ""))[:500], "ui")
                for owner in [o for o in (b.get("owner_ids") or [])][:10]:
                    social.add_owner(con, eid, str(owner), b.get("status", "unverified"), str(b.get("basis", "")), str(b.get("evidence", "")))
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            name = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()[0]
            return 200, {"id": eid, "name": name, "created": created}
        finally:
            con.close()

    def add_owner(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                lid = social.add_owner(con, m.group(1), str(b.get("owner_id", "")), b.get("status", "unverified"), str(b.get("basis", "")), str(b.get("evidence", "")))
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"link_id": lid}
        finally:
            con.close()

    def remove_owner(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            social.remove_owner(con, m.group(1), m.group(2))
            con.commit()
            return 200, {"ok": True}
        finally:
            con.close()

    routes.add("GET", r"/api/social/platforms", platforms)
    routes.add("POST", r"/api/social", create)
    routes.add("POST", r"/api/social/([0-9a-f-]{36})/owners", add_owner)
    routes.add("DELETE", r"/api/social/([0-9a-f-]{36})/owners/([0-9a-f-]{36})", remove_owner)
