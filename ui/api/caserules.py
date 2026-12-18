"""API for the Case rules page (datastore/caserules.py): list, add, change and turn off rules; the rules on one record (shown on its page)."""
from datastore import caserules, store
from . import _db
from .. import who

def _name(con, t, tid):
    """A readable name for a rule's target."""
    try:
        if t == "entity":
            r = con.execute("SELECT name FROM entities WHERE id=?", (tid,)).fetchone()
        elif t == "evidence":
            r = con.execute("SELECT ev_id || ' ' || title FROM evidence WHERE ev_id=?", (tid,)).fetchone()
        elif t == "link":
            r = con.execute("SELECT a.name || ' — ' || b.name || ' (' || l.kind || ')' FROM links l JOIN entities a ON a.id=l.a_entity_id JOIN entities b ON b.id=l.b_entity_id WHERE l.id=?", (tid,)).fetchone()
        elif t == "finding":
            r = con.execute("SELECT title FROM findings WHERE id=?", (tid,)).fetchone()
        elif t == "table":
            r = con.execute("SELECT title FROM data_tables WHERE name=?", (tid,)).fetchone()
        else:
            return tid
    except Exception:
        return tid
    return r[0] if r else f"{tid} (no longer in the case)"

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"rules": [], "kinds": caserules.TEXT}
        try:
            rows = caserules.rules(con, active_only=(q or {}).get("all") != "1")
            return 200, {"rules": [r | {"target_name": _name(con, r["target_type"], r["target_id"]), "history": caserules.history(con, r["id"])} for r in rows],
                         "kinds": caserules.TEXT}
        finally:
            con.close()

    def write(fn):
        con = store.connect(_db.path(ctx))
        try:
            try:
                out = fn(con)
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, out
        finally:
            con.close()

    def create(ctx, m, body, q=None):
        b = body or {}
        return write(lambda con: {"id": caserules.add(con, str(b.get("kind", "")), str(b.get("target_type", "")), str(b.get("target_id", "")),
                                                      str(b.get("label", "")), str(b.get("note", "")), who.name())})

    def change(ctx, m, body, q=None):
        b = body or {}
        return write(lambda con: caserules.update(con, m.group(1), b.get("label"), b.get("note"), b.get("active"), who.name(), kind=b.get("kind"), target_id=b.get("target_id")) or {"ok": True})

    def for_target(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"rules": []}
        try:
            return 200, {"rules": [r | {"text": caserules.TEXT[r["kind"]]} for r in caserules.for_target(con, q.get("type", ""), q.get("id", ""))]}
        finally:
            con.close()

    routes.add("GET", r"/api/caserules", listing)
    routes.add("POST", r"/api/caserules", create)
    routes.add("GET", r"/api/caserules/for", for_target)
    routes.add("PUT", r"/api/caserules/([0-9a-f-]{36})", change)
