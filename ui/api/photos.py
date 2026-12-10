"""API for photos on entities: upload (the image bytes as the request body), list, view, caption, main photo, remove. See datastore/photos.py."""
from pathlib import Path
from datastore import photos, store
from . import _db
from ..responses import Raw

def register(routes, ctx):
    def run(fn):
        con = store.connect(_db.path(ctx))
        try:
            try:
                out = fn(con)
            except LookupError as e:
                con.rollback(); return 404, {"error": str(e)}
            except ValueError as e:
                con.rollback(); return 400, {"error": str(e)}
            con.commit()
            return 200, out
        finally:
            con.close()

    def upload(ctx, m, body, q=None):
        if not isinstance(body, dict) or "raw" not in body:
            return 415, {"error": "send the image itself (content-type image/jpeg, png, gif or webp)"}
        q = q or {}
        def go(con):
            pid, created = photos.add(con, ctx.case_dir, m.group(1), body["raw"], q.get("caption", "")[:300], q.get("source", "") or body.get("filename", ""))
            return {"id": pid, "created": created}
        return run(go)

    def view(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = con.execute("SELECT path, mime FROM entity_photos WHERE id=?", (m.group(1),)).fetchone()
        finally:
            con.close()
        if r is None:
            return 404, {"error": "no such photo"}
        root = Path(ctx.case_dir).resolve()
        p = (root / r[0]).resolve()
        if root not in p.parents or not p.is_file():
            return 404, {"error": "the file is missing from the case folder"}
        return 200, Raw(p.read_bytes(), r[1], {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
                                                "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Disposition": "inline"})

    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            return 200, photos.of_entities(con, [m.group(1)])[m.group(1)]
        finally:
            con.close()

    def patch(ctx, m, body, q=None):
        b = body or {}
        def go(con):
            if b.get("primary"):
                photos.set_primary(con, m.group(1))
            photos.update(con, m.group(1), b.get("caption"), b.get("source"))
            return {"ok": True}
        return run(go)

    def delete(ctx, m, body, q=None):
        def go(con):
            photos.remove(con, ctx.case_dir, m.group(1))
            return {"ok": True}
        return run(go)

    ID = r"([0-9a-f-]{36})"
    routes.add("POST", rf"/api/entities/{ID}/photos", upload)
    routes.add("GET", rf"/api/entities/{ID}/photos", listing)
    routes.add("GET", rf"/api/photos/{ID}", view)
    routes.add("PUT", rf"/api/photos/{ID}", patch)
    routes.add("DELETE", rf"/api/photos/{ID}", delete)
