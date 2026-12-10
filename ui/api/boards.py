"""API for boards (governing bodies tied to a parent entity) and their vote analytics. Read-only analytics over board_notes; see datastore/boardvotes.py."""
from datastore import boards, boardvotes, store
from . import _db

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"boards": []}
        try:
            out = boards.listing(con)
            out_unassigned = con.execute("SELECT loaded_from, COUNT(*) FROM board_notes WHERE board_id IS NULL AND kind IN ('vote','event') GROUP BY 1").fetchall()
            return 200, {"boards": out, "unassigned": [{"source": a, "count": b} for a, b in out_unassigned]}
        finally:
            con.close()

    def write(fn):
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

    def create(ctx, m, body, q=None):
        b = body or {}
        def go(con):
            bid, made = boards.create(con, str(b.get("name", "")), str(b.get("parent_name", "")), b.get("parent_id") or None)
            return {"id": bid, "created": made}
        return write(go)

    def claim(ctx, m, body, q=None):
        b = body or {}
        def go(con):
            if con.execute("SELECT 1 FROM entities WHERE id=?", (m.group(1),)).fetchone() is None:
                raise LookupError("no such board")
            return {"assigned": boards.claim(con, m.group(1), (b.get("source") or None))}
        return write(go)

    def band(ctx, m, body, q=None):
        b = body or {}
        return write(lambda con: {"id": boards.add_band(con, m.group(1), str(b.get("label", "")), str(b.get("start", "")), str(b.get("end", "")), str(b.get("role", "")))})

    def analytics(ctx, m, body, q=None):
        fn = boardvotes.HANDLERS.get(m.group(2))
        if fn is None:
            return 404, {"error": "unknown analysis"}
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            D = boardvotes.load(con, m.group(1))
            if not D["order"] and m.group(2) != "meta":
                return 200, {"error": "this board has no recorded votes yet"}
            return 200, fn(D, q or {})
        except ValueError as e:
            return 400, {"error": str(e)}
        finally:
            con.close()

    ID = r"([0-9a-f-]{36})"
    routes.add("GET", r"/api/boards", listing)
    routes.add("POST", r"/api/boards", create)
    routes.add("POST", rf"/api/boards/{ID}/claim", claim)
    routes.add("POST", rf"/api/boards/{ID}/bands", band)
    routes.add("GET", rf"/api/boards/{ID}/votes/(meta|series|matrix|votes|member)", analytics)
