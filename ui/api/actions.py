"""API for the Actions page: list actions with filters; confirm a status (marks it manual)."""
from datastore import store
from . import _db

STATUSES = ("new", "pending", "complete")
KINDS = ("records_request", "outreach", "draft", "follow_up")

SORTS = {"ref": "(CASE WHEN a.ref GLOB '[0-9]*' THEN '0' ELSE substr(a.ref,1,1) END || printf('%06d', CAST(ltrim(a.ref,'ABCDEFGHIJKLMNOPQRSTUVWXYZ') AS INTEGER)))", "kind": "a.kind", "title": "a.title COLLATE NOCASE", "to": "e.name COLLATE NOCASE", "sent": "a.sent_date",
         "status": "CASE a.status WHEN 'new' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END", "evidence": "a.source_evidence"}

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "counts": {}}
        try:
            where, args = [], []
            if q.get("status") in STATUSES:
                where.append("a.status=?"); args.append(q["status"])
            if q.get("kind") in KINDS:
                where.append("a.kind=?"); args.append(q["kind"])
            if q.get("q"):
                where.append("(a.title LIKE ? ESCAPE '\\' OR a.ref LIKE ? ESCAPE '\\' OR a.status_text LIKE ? ESCAPE '\\' OR e.name LIKE ? ESCAPE '\\')")
                args += [_db.like(q["q"])] * 4
            sql = f"""SELECT a.id,a.ref,a.kind,a.title,e.name AS to_name,s.name AS subject_name,a.sent_date,a.status,a.status_text,
                             a.status_basis,a.thread_ref,a.source_evidence,a.updated,a.loaded_from
                      FROM actions a LEFT JOIN entities e ON e.id=a.to_entity_id LEFT JOIN entities s ON s.id=a.subject_entity_id
                      {'WHERE ' + ' AND '.join(where) if where else ''}
                      {_db.order_by(q, SORTS, "CASE a.status WHEN 'new' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, COALESCE(a.sent_date,'') DESC, a.ref", "a.ref")}
                      LIMIT 500"""
            rows = [dict(r) for r in con.execute(sql, args)]
            counts = dict(con.execute("SELECT status, COUNT(*) FROM actions GROUP BY status").fetchall())
            return 200, {"datastore": True, "rows": rows, "counts": counts}
        finally:
            con.close()

    def set_status(ctx, m, body, q=None):
        status = (body or {}).get("status")
        if status not in STATUSES:
            return 400, {"error": "status must be new, pending or complete"}
        if not _db.path(ctx).exists():
            return 404, {"error": "no datastore"}
        con = _db.rw(ctx)
        try:
            cur = con.execute("UPDATE actions SET status=?, status_basis='manual', updated=? WHERE id=?", (status, store.today(), m.group(1)))
            con.commit()
            if cur.rowcount == 0:
                return 404, {"error": "no such action"}
            return 200, {"id": m.group(1), "status": status, "status_basis": "manual"}
        finally:
            con.close()

    routes.add("GET", r"/api/actions", listing)
    routes.add("PUT", r"/api/actions/([0-9a-f-]{36})/status", set_status)
