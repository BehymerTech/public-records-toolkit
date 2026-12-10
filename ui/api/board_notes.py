"""API for the Board notes page: filter and page through votes, events and notes; fetch one with its roll call."""
import json
from . import _db

KINDS = ("vote", "event", "note")

SORTS = {"date": "meeting_date", "kind": "kind", "item": "item_ref", "title": "title COLLATE NOCASE", "result": "result",
         "yes": "yes_n", "evidence": "source_evidence"}

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0, "counts": {}}
        try:
            where, args = [], []
            if q.get("kind") in KINDS:
                where.append("kind=?"); args.append(q["kind"])
            if q.get("from"):
                where.append("meeting_date>=?"); args.append(q["from"])
            if q.get("to"):
                where.append("meeting_date<=?"); args.append(q["to"])
            if q.get("q"):
                where.append("(title LIKE ? ESCAPE '\\' OR body_md LIKE ? ESCAPE '\\' OR item_ref LIKE ? ESCAPE '\\' OR mover LIKE ? ESCAPE '\\')")
                args += [_db.like(q["q"])] * 4
            w = "WHERE " + " AND ".join(where) if where else ""
            total = con.execute(f"SELECT COUNT(*) FROM board_notes {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            order = _db.order_by(q, SORTS, "meeting_date DESC, kind, record_ref", "meeting_date DESC, kind, record_ref")
            rows = [dict(r) for r in con.execute(
                f"""SELECT id,kind,meeting_date,meeting_type,item_ref,title,result,yes_n,no_n,abstain_n,absent_n,source_evidence,tier
                    FROM board_notes {w} {order} LIMIT ? OFFSET ?""", args + [limit, offset])]
            counts = dict(con.execute("SELECT kind, COUNT(*) FROM board_notes GROUP BY kind").fetchall())
            return 200, {"datastore": True, "rows": rows, "total": total, "counts": counts, "limit": limit, "offset": offset}
        finally:
            con.close()

    def detail(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = con.execute("SELECT * FROM board_notes WHERE id=?", (m.group(1),)).fetchone()
            if r is None:
                return 404, {"error": "no such note"}
            d = dict(r)
            d["ballots"] = json.loads(d.pop("ballots_json") or "{}")
            return 200, d
        finally:
            con.close()

    routes.add("GET", r"/api/board-notes", listing)
    routes.add("GET", r"/api/board-notes/([0-9a-f-]{36})", detail)
