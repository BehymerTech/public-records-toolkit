"""API for the Findings page: findings about people and organizations, and the claims the work relies on."""
import re
from datastore import findings as findings_mod, store
from . import _db

CLEARED = "(f.category IN ('cleared','not-needed') OR f.status='cleared')"      # same meaning as the Cleared tag rule
CLAIM_STATUS = ("draft", "supported", "disputed", "retracted")
CONFIDENCE = ("unrated", "low", "medium", "high")
FSORTS = {"name": "e.name COLLATE NOCASE", "category": "f.category", "status": "f.status", "role": "f.role COLLATE NOCASE", "issue": "f.issue COLLATE NOCASE", "evidence": "f.source_evidence", "updated": "f.updated"}
CSORTS = {"ref": "c.ref", "claim": "c.claim COLLATE NOCASE", "status": "c.status", "confidence": "CASE c.confidence WHEN 'high' THEN 3 WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0 END",
          "subject": "e.name COLLATE NOCASE", "updated": "c.updated"}

def register(routes, ctx):
    def findings(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0}
        try:
            where, args = [], []
            for k, col in (("category", "f.category"), ("status", "f.status")):
                if q.get(k):
                    where.append(f"{col}=?"); args.append(q[k])
            asked_cleared = q.get("category") in ("cleared", "not-needed") or q.get("status") == "cleared"
            if q.get("hide_cleared") == "1" and not asked_cleared:         # asking for the cleared category itself always shows it
                where.append(f"NOT {CLEARED}")
            if q.get("id"):                                              # one finding, for a link to it from another page
                where.append("f.id=?"); args.append(q["id"])
            if q.get("q"):
                where.append("(e.name LIKE ? ESCAPE '\\' OR f.issue LIKE ? ESCAPE '\\' OR f.detail LIKE ? ESCAPE '\\' OR f.role LIKE ? ESCAPE '\\')")
                args += [_db.like(q["q"])] * 4
            w = "WHERE " + " AND ".join(where) if where else ""
            frm = "FROM findings f LEFT JOIN entities e ON e.id=f.entity_id"
            total = con.execute(f"SELECT COUNT(*) {frm} {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            rows = [dict(r) for r in con.execute(
                f"""SELECT f.id,f.entity_id,e.name,f.category,f.status,f.role,f.issue,f.detail,f.notified,f.source_evidence,f.tier,f.updated {frm} {w}
                    {_db.order_by(q, FSORTS, "f.category, e.name COLLATE NOCASE, f.id", "e.name COLLATE NOCASE, f.id")} LIMIT ? OFFSET ?""", args + [limit, offset])]
            refs = {}
            for fid, ref in con.execute("SELECT cf.finding_id, c.ref FROM claim_findings cf JOIN claims c ON c.id=cf.claim_id ORDER BY c.ref"):
                refs.setdefault(fid, []).append(ref)
            for r in rows:
                r["claims"] = refs.get(r["id"], [])
            facets = {k: dict(con.execute(f"SELECT {k}, COUNT(*) FROM findings GROUP BY {k} ORDER BY 2 DESC").fetchall()) for k in ("category", "status")}
            cleared = con.execute(f"SELECT COUNT(*) FROM findings f WHERE {CLEARED}").fetchone()[0]
            known = [k for k in facets["status"] if k]
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset, "facets": facets, "cleared_count": cleared,
                         "statuses": list(findings_mod.STANDARD) + [k for k in known if k not in findings_mod.STANDARD]}
        finally:
            con.close()

    def _change(ctx, ids, status, how):
        con = _db.rw(ctx)
        try:
            res = findings_mod.set_status(con, ids, status, how)
            con.commit()
            return res
        finally:
            con.close()

    def set_one(ctx, m, body, q=None):
        try:
            res = _change(ctx, [m.group(1)], (body or {}).get("status"), "ui")
        except ValueError as e:
            return 400, {"error": str(e)}
        return (404, {"error": "no such finding"}) if res["missing"] else (200, {"id": m.group(1), "status": body["status"].strip(), **res})

    def set_many(ctx, m, body, q=None):
        ids = (body or {}).get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return 400, {"error": "send ids: a list of finding ids"}
        try:
            return 200, _change(ctx, ids, (body or {}).get("status"), "bulk")
        except ValueError as e:
            return 400, {"error": str(e)}

    def history(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            return 200, {"rows": findings_mod.history(con, m.group(1))}
        finally:
            con.close()

    def claims(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0}
        try:
            where, args = [], []
            for k, col, ok in (("status", "c.status", CLAIM_STATUS), ("confidence", "c.confidence", CONFIDENCE)):
                if q.get(k) in ok:
                    where.append(f"{col}=?"); args.append(q[k])
            if q.get("ref"):                                             # one claim, for a link to it from another page
                where.append("c.ref=?"); args.append(q["ref"])
            if q.get("q"):
                where.append("(c.claim LIKE ? ESCAPE '\\' OR c.basis LIKE ? ESCAPE '\\' OR c.ref LIKE ? ESCAPE '\\')")
                args += [_db.like(q["q"])] * 3
            w = "WHERE " + " AND ".join(where) if where else ""
            frm = "FROM claims c LEFT JOIN entities e ON e.id=c.subject_entity_id"
            total = con.execute(f"SELECT COUNT(*) {frm} {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            rows = [dict(r) for r in con.execute(
                f"""SELECT c.id,c.ref,c.claim,c.status,c.confidence,c.tier,c.subject_entity_id,e.name AS subject,c.source_evidence,c.basis,c.result,c.derived_from,c.created,c.updated {frm} {w}
                    {_db.order_by(q, CSORTS, "c.updated DESC, c.ref", "c.ref")} LIMIT ? OFFSET ?""", args + [limit, offset])]
            ids = [r["id"] for r in rows]
            linked = {}
            if ids:
                for cid, fid, name, issue in con.execute(
                        f"""SELECT cf.claim_id, f.id, COALESCE(e.name,''), f.issue FROM claim_findings cf JOIN findings f ON f.id=cf.finding_id
                            LEFT JOIN entities e ON e.id=f.entity_id WHERE cf.claim_id IN ({",".join("?" * len(ids))}) ORDER BY f.issue""", ids):
                    linked.setdefault(cid, []).append({"id": fid, "label": (name + ": " if name else "") + issue})
            for r in rows:
                r["findings"] = linked.get(r["id"], [])
            counts = dict(con.execute("SELECT status, COUNT(*) FROM claims GROUP BY status").fetchall())
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset, "counts": counts}
        finally:
            con.close()

    def check(status, basis, evidence):
        if status == "supported" and not (basis.strip() and evidence.strip()):
            return "A claim can be marked supported only with a basis (how it is known) and the evidence it rests on."
        return None

    def add_claim(ctx, m, body, q=None):
        b = body or {}
        text = str(b.get("claim", "")).strip()
        status, conf = b.get("status", "draft"), b.get("confidence", "unrated")
        basis, ev = str(b.get("basis", "")), str(b.get("source_evidence", ""))
        if not text or len(text) > 10000:
            return 400, {"error": "claim text is required (up to 10000 characters)"}
        if status not in CLAIM_STATUS or conf not in CONFIDENCE:
            return 400, {"error": "unknown status or confidence"}
        if ev and not re.fullmatch(r"EV-\d{4}(;\s*EV-\d{4})*", ev.strip()):
            return 400, {"error": "evidence must be EV ids like EV-0001; EV-0002"}
        err = check(status, basis, ev)
        if err:
            return 400, {"error": err}
        con = store.connect(_db.path(ctx))
        try:
            n = con.execute("SELECT COUNT(*) FROM claims WHERE loaded_from='ui'").fetchone()[0] + 1
            while con.execute("SELECT 1 FROM claims WHERE loaded_from='ui' AND ref=?", (f"C-{n:04d}",)).fetchone():
                n += 1
            cid = store.new_id()
            con.execute("""INSERT INTO claims(id,ref,claim,status,confidence,tier,subject_entity_id,source_evidence,basis,result,created,updated,loaded_from)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'ui')""",
                        (cid, f"C-{n:04d}", text, status, conf, str(b.get("tier", ""))[:4], b.get("subject_entity_id") or None, ev.strip(), basis[:4000], str(b.get("result", ""))[:4000], store.today(), store.today()))
            try:
                set_findings(con, cid, b.get("finding_ids"))
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"id": cid, "ref": f"C-{n:04d}"}
        finally:
            con.close()

    def set_findings(con, claim_id, finding_ids):
        """Replace the findings a claim rests on. Unknown ids are an error, never silently dropped."""
        ids = list(dict.fromkeys(str(i) for i in (finding_ids or [])))
        if len(ids) > 200:
            raise ValueError("too many findings")
        for i in ids:
            if con.execute("SELECT 1 FROM findings WHERE id=?", (i,)).fetchone() is None:
                raise ValueError("no such finding: " + i)
        con.execute("DELETE FROM claim_findings WHERE claim_id=?", (claim_id,))
        con.executemany("INSERT INTO claim_findings(claim_id, finding_id, created) VALUES (?,?,?)", [(claim_id, i, store.today()) for i in ids])

    def claim_findings(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            if con.execute("SELECT 1 FROM claims WHERE id=?", (m.group(1),)).fetchone() is None:
                return 404, {"error": "no such claim"}
            try:
                set_findings(con, m.group(1), (body or {}).get("finding_ids"))
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"id": m.group(1)}
        finally:
            con.close()

    def edit_claim(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            row = con.execute("SELECT status, basis, source_evidence FROM claims WHERE id=?", (m.group(1),)).fetchone()
            if row is None:
                return 404, {"error": "no such claim"}
            status = b.get("status", row[0]); conf = b.get("confidence")
            basis, ev = b.get("basis", row[1]), b.get("source_evidence", row[2])
            if status not in CLAIM_STATUS or (conf is not None and conf not in CONFIDENCE):
                return 400, {"error": "unknown status or confidence"}
            err = check(status, basis, ev)
            if err:
                return 400, {"error": err}
            con.execute("UPDATE claims SET status=?, confidence=COALESCE(?,confidence), basis=?, source_evidence=?, updated=? WHERE id=?",
                        (status, conf, str(basis)[:4000], str(ev)[:400], store.today(), m.group(1)))
            con.commit()
            return 200, {"id": m.group(1), "status": status}
        finally:
            con.close()

    if _db.path(ctx).exists():
        store.connect(_db.path(ctx)).close()
    routes.add("GET", r"/api/findings", findings)
    routes.add("PUT", r"/api/findings/([0-9a-f-]{36})/status", set_one)
    routes.add("POST", r"/api/findings/status", set_many)
    routes.add("GET", r"/api/findings/([0-9a-f-]{36})/history", history)
    routes.add("GET", r"/api/claims", claims)
    routes.add("POST", r"/api/claims", add_claim)
    routes.add("PUT", r"/api/claims/([0-9a-f-]{36})", edit_claim)
    routes.add("PUT", r"/api/claims/([0-9a-f-]{36})/findings", claim_findings)
