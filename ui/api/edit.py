"""API for editing entities and facts by hand (cleanup). See datastore/edit.py for the rules; every change is logged."""
from datastore import create, edit, store
from . import _db
from .. import who

def register(routes, ctx):
    def run(fn, ok=200):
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
            return ok, out
        finally:
            con.close()

    def post_entity(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                out = create.create(con, b.get("type", ""), b.get("fields") or {}, force=bool(b.get("force")))
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return (200, out) if out["created"] else (409, dict(out, error="already recorded"))
        finally:
            con.close()

    def post_alias(ctx, m, body, q=None):
        b = body or {}
        return run(lambda con: {"alias": edit.add_alias(con, m.group(1), b.get("alias", ""), str(b.get("note", "")))})

    def del_alias(ctx, m, body, q=None):
        return run(lambda con: edit.remove_alias(con, m.group(1), m.group(2)) or {"ok": True})

    def put_entity(ctx, m, body, q=None):
        b = body or {}
        return run(lambda con: {"changed": edit.edit_entity(con, m.group(1), b.get("name"), b.get("description"), b.get("type"), b.get("keep_alias", True) is not False)})

    def del_entity(ctx, m, body, q=None):
        force = str((q or {}).get("force", "")) == "1"                       # ticked in the dialog: clear what still points at the record as well
        return run(lambda con: edit.delete_entity(con, m.group(1), force=force, actor=who.name()))

    def refs(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            return 200, {"references": edit.references(con, m.group(1)), "force_removes": list(edit.FORCE_REMOVES)}
        finally:
            con.close()

    def post_fact(ctx, m, body, q=None):
        b = body or {}
        return run(lambda con: {"id": edit.add_fact(con, m.group(1), b.get("field", ""), b.get("value", ""), str(b.get("note", "")), b.get("date"))})

    def put_fact(ctx, m, body, q=None):
        b = body or {}
        return run(lambda con: {"changed": edit.edit_fact(con, m.group(1), b.get("value"), b.get("note"), b.get("date"), b.get("date_end"))})

    def del_fact(ctx, m, body, q=None):
        return run(lambda con: edit.delete_fact(con, m.group(1)) or {"ok": True})

    def put_account(ctx, m, body, q=None):
        b = body or {}
        return run(lambda con: {"changed": edit.edit_account(con, m.group(1), b.get("platform"), b.get("handle"))})

    def edits(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            return 200, edit.history(con, m.group(1))
        finally:
            con.close()

    ID = r"([0-9a-f-]{36})"
    routes.add("POST", r"/api/entities", post_entity)
    routes.add("PUT", rf"/api/entities/{ID}", put_entity)
    routes.add("DELETE", rf"/api/entities/{ID}", del_entity)
    routes.add("GET", rf"/api/entities/{ID}/references", refs)
    routes.add("GET", rf"/api/entities/{ID}/edits", edits)
    routes.add("POST", rf"/api/entities/{ID}/aliases", post_alias)
    routes.add("DELETE", rf"/api/entities/{ID}/aliases/{ID}", del_alias)
    routes.add("POST", rf"/api/entities/{ID}/facts", post_fact)
    routes.add("PUT", rf"/api/entities/{ID}/account", put_account)
    routes.add("PUT", rf"/api/facts/{ID}", put_fact)
    routes.add("DELETE", rf"/api/facts/{ID}", del_fact)
