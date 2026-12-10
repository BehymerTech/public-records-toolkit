"""API for the People page: search entities (people, businesses, addresses) and open one with its facts, grouped by field."""
from . import _db

TYPES = ("Person", "Business", "Address")
SORTS = {"name": "e.name COLLATE NOCASE", "type": "e.type",
         "state_id": "(SELECT value FROM facts f WHERE f.entity_id=e.id AND f.field='state_id' LIMIT 1)",
         "facts": "(SELECT COUNT(*) FROM facts f WHERE f.entity_id=e.id)", "sources": "e.source_evidence", "updated": "e.updated"}

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0}
        try:
            where, args = [], []
            if q.get("type") in TYPES:
                where.append("e.type=?"); args.append(q["type"])
            flag = q.get("flag")
            if flag == "ambiguous":
                where.append("EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='bucket')")
            elif flag == "state_id":
                where.append("EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='state_id')")
            elif flag == "no_id":
                where.append("e.type='Person' AND NOT EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='state_id')")
            if q.get("q"):
                where.append("(e.name LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field IN ('alias','state_id') AND f.value LIKE ? ESCAPE '\\'))")
                args += [_db.like(q["q"])] * 2
            w = "WHERE " + " AND ".join(where) if where else ""
            total = con.execute(f"SELECT COUNT(*) FROM entities e {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            order = _db.order_by(q, SORTS, "e.name COLLATE NOCASE, e.id", "e.name COLLATE NOCASE, e.id")
            rows = [dict(r) for r in con.execute(
                f"""SELECT e.id, e.type, e.name, e.description, e.source_evidence, e.updated,
                           (SELECT COUNT(*) FROM facts f WHERE f.entity_id=e.id) AS fact_count,
                           (SELECT value FROM facts f WHERE f.entity_id=e.id AND f.field='state_id' LIMIT 1) AS state_id,
                           EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='bucket') AS ambiguous
                    FROM entities e {w} {order} LIMIT ? OFFSET ?""", args + [limit, offset])]
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset}
        finally:
            con.close()

    def detail(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            e = con.execute("SELECT * FROM entities WHERE id=?", (m.group(1),)).fetchone()
            if e is None:
                return 404, {"error": "no such entity"}
            per_field = _db.intval(q.get("limit"), 100, 1, 5000)
            groups = {}
            for f, n in con.execute("SELECT field, COUNT(*) FROM facts WHERE entity_id=? GROUP BY field ORDER BY field", (e["id"],)):
                rows = [dict(r) for r in con.execute(
                    """SELECT f.value, f.note, f.date, f.source_evidence, f.tier, f.record_ref, f.match_basis, f.loaded_from, r.name AS related_name, f.related_entity_id
                       FROM facts f LEFT JOIN entities r ON r.id=f.related_entity_id WHERE f.entity_id=? AND f.field=?
                       ORDER BY (f.date IS NULL), f.date DESC, f.value LIMIT ?""", (e["id"], f, per_field))]
                groups[f] = {"count": n, "shown": len(rows), "rows": rows}
            incoming = [dict(r) for r in con.execute(
                """SELECT f.field, f.value, e2.id, e2.name, e2.type FROM facts f JOIN entities e2 ON e2.id=f.entity_id
                   WHERE f.related_entity_id=? LIMIT 50""", (e["id"],))]
            actions = [dict(r) for r in con.execute(
                "SELECT id, ref, kind, title, status, status_basis FROM actions WHERE subject_entity_id=? OR to_entity_id=? ORDER BY ref LIMIT 50", (e["id"], e["id"]))]
            notes = [dict(r) for r in con.execute(
                "SELECT id, kind, meeting_date, title FROM board_notes WHERE entity_id=? ORDER BY meeting_date DESC LIMIT 50", (e["id"],))]
            return 200, {"entity": dict(e), "facts": groups, "incoming": incoming, "actions": actions, "board_notes": notes}
        finally:
            con.close()

    routes.add("GET", r"/api/people", listing)
    routes.add("GET", r"/api/people/([0-9a-f-]{36})", detail)
