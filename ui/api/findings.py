"""API for the Findings page: what is known, or said, about people and organizations, how sure it is and what it rests on. The rules are in datastore/findings.py."""
from datastore import findings as fm, store
from . import _db
from .. import who

CLEARED = "(f.category IN ('cleared','not-needed') OR f.status='cleared')"      # same meaning as the Cleared tag rule
CONF = "CASE f.confidence WHEN 'high' THEN 3 WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0 END"
STAT = "CASE f.status " + " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(fm.STATUSES)) + " ELSE 99 END"
SORTS = {"ref": "f.ref", "name": "e.name COLLATE NOCASE", "category": "f.category", "status": STAT, "confidence": CONF, "issue": "f.issue COLLATE NOCASE", "evidence": "f.source_evidence", "updated": "f.updated"}

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0}
        try:
            where, args = [], []
            for k in ("category", "status", "confidence", "ref", "id"):
                if q.get(k):
                    where.append(f"f.{k}=?"); args.append(q[k])
            asked_cleared = q.get("category") in ("cleared", "not-needed") or q.get("status") == "cleared"
            if q.get("view") in ("work", "settled") and not (q.get("status") or q.get("id") or q.get("ref")):      # a status asked for by name shows whatever the view
                where.append(f"f.status {'IN' if q['view'] == 'work' else 'NOT IN'} ({','.join('?' * len(fm.NEEDS_WORK))})"); args += fm.NEEDS_WORK
            if q.get("hide_cleared") == "1" and not asked_cleared:         # asking for the cleared ones always shows them
                where.append(f"NOT {CLEARED}")
            if q.get("q"):
                fields = ("e.name", "f.issue", "f.detail", "f.role", "f.basis", "f.needs", "f.ref")
                where.append("(" + " OR ".join(f"{x} LIKE ? ESCAPE '\\'" for x in fields) + ")"); args += [_db.like(q["q"])] * len(fields)
            w = "WHERE " + " AND ".join(where) if where else ""
            frm = "FROM findings f LEFT JOIN entities e ON e.id=f.entity_id"
            total = con.execute(f"SELECT COUNT(*) {frm} {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            rows = [dict(r) for r in con.execute(
                f"""SELECT f.id,f.ref,f.entity_id,e.name,f.category,f.status,f.status_note,f.confidence,f.role,f.issue,f.detail,f.basis,f.result,f.needs,f.notified,f.source_evidence,f.tier,f.created,f.updated {frm} {w}
                    {_db.order_by(q, SORTS, "f.updated DESC, f.ref DESC", "f.ref")} LIMIT ? OFFSET ?""", args + [limit, offset])]
            ids = [r["id"] for r in rows]
            links = {"rests_on": {}, "supports": {}}
            if ids:
                ph = ",".join("?" * len(ids))
                for key, mine, other in (("rests_on", "finding_id", "rests_on"), ("supports", "rests_on", "finding_id")):
                    for a, i, ref, name, issue in con.execute(f"""SELECT s.{mine}, o.id, o.ref, COALESCE(e.name,''), o.issue FROM finding_support s JOIN findings o ON o.id=s.{other}
                                                                  LEFT JOIN entities e ON e.id=o.entity_id WHERE s.{mine} IN ({ph}) ORDER BY o.ref""", ids):
                        links[key].setdefault(a, []).append({"id": i, "ref": ref, "label": (name + ": " if name else "") + issue})
            for r in rows:
                r["rests_on"], r["supports"] = links["rests_on"].get(r["id"], []), links["supports"].get(r["id"], [])
            facets = {k: dict(con.execute(f"SELECT {k}, COUNT(*) FROM findings GROUP BY {k} ORDER BY 2 DESC").fetchall()) for k in ("category", "status", "confidence")}
            work = sum(n for k, n in facets["status"].items() if k in fm.NEEDS_WORK)
            cleared = con.execute(f"SELECT COUNT(*) FROM findings f WHERE {CLEARED}").fetchone()[0]
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset, "facets": facets, "cleared_count": cleared, "work_count": work, "settled_count": sum(facets["status"].values()) - work, "statuses": list(fm.STATUSES), "confidences": list(fm.CONFIDENCE)}
        finally:
            con.close()

    def _write(ctx, fn):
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

    def add(ctx, m, body, q=None):
        return _write(ctx, lambda con: fm.add(con, body or {}, who.name()))

    def edit(ctx, m, body, q=None):
        return _write(ctx, lambda con: fm.edit(con, m.group(1), body or {}, who.name()))

    def set_many(ctx, m, body, q=None):
        ids = (body or {}).get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return 400, {"error": "send ids: a list of finding ids"}
        return _write(ctx, lambda con: fm.set_status(con, ids, (body or {}).get("status"), who.name()))

    def history(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            return 200, {"rows": fm.history(con, m.group(1))}
        finally:
            con.close()

    if _db.path(ctx).exists():
        store.connect(_db.path(ctx)).close()
    routes.add("GET", r"/api/findings", listing)
    routes.add("POST", r"/api/findings", add)
    routes.add("PUT", r"/api/findings/([0-9a-f-]{36})", edit)
    routes.add("POST", r"/api/findings/status", set_many)
    routes.add("GET", r"/api/findings/([0-9a-f-]{36})/history", history)
