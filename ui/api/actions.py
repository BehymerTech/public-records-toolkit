"""API for the Actions page: list with lifecycle (due, age, who moves next), one action with its events, edit lifecycle
fields, record an event, confirm a status (marks it manual)."""
import datetime
from datastore import actions as actions_mod, aiqueue, lifecycle, store
from . import _db

STATUSES = ("new", "pending", "complete")
KINDS = ("records_request", "outreach", "draft", "follow_up")
EDITABLE = {"due_date": "date", "due_basis": "basis", "jurisdiction": "text", "next_step": "text", "last_contact": "date",
            "closed_date": "date", "portal_ref": "text", "thread_ref": "text", "title": "text", "status_text": "text"}

SORTS = {"ref": "(CASE WHEN a.ref GLOB '[0-9]*' THEN '0' ELSE substr(a.ref,1,1) END || printf('%06d', CAST(ltrim(a.ref,'ABCDEFGHIJKLMNOPQRSTUVWXYZ') AS INTEGER)))", "kind": "a.kind", "title": "a.title COLLATE NOCASE", "to": "e.name COLLATE NOCASE", "sent": "a.sent_date",
         "due": "a.due_date", "status": "CASE a.status WHEN 'new' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END", "evidence": "a.source_evidence"}

COLS = """a.id,a.ref,a.kind,a.title,e.name AS to_name,s.name AS subject_name,a.sent_date,a.status,a.status_text,
          a.status_basis,a.thread_ref,a.source_evidence,a.updated,a.loaded_from,a.due_date,a.due_basis,a.jurisdiction,a.next_step,
          a.last_contact,a.closed_date,a.portal_ref,a.ai_class,a.ai_class_basis,a.ai_state,a.ai_result,a.ai_at,a.review_state"""
FROM = "FROM actions a LEFT JOIN entities e ON e.id=a.to_entity_id LEFT JOIN entities s ON s.id=a.subject_entity_id"

def _today():
    return datetime.date.today()

def _decorate(con, rows):
    """Add age, phase and attention reasons to action dicts."""
    last = {r[0]: (r[1], r[2]) for r in con.execute(
        """SELECT x.action_id, x.kind, x.event_date FROM action_events x WHERE x.id=(SELECT y.id FROM action_events y
           WHERE y.action_id=x.action_id AND y.kind!='note' ORDER BY y.event_date DESC, y.rowid DESC LIMIT 1)""")}
    latest = {r[0]: (r[1], r[2]) for r in con.execute("SELECT action_id, MAX(event_date), COUNT(*) FROM action_events GROUP BY action_id")}
    for a in rows:
        kind, _ = last.get(a["id"], (None, None))
        cands = [d for d in (latest.get(a["id"], (None,))[0], a["last_contact"]) if d]
        la = max(cands) if cands else None
        a["last_event_kind"] = kind
        a["event_count"] = latest.get(a["id"], (None, 0))[1]
        a["last_activity"] = la
        sent = lifecycle.parse(a["sent_date"])
        a["age_days"] = (_today() - sent).days if sent and a["status"] != "complete" else None
        a["phase"], a["attention"] = lifecycle.assess(a, kind, la, _today())
        a["owner"], a["owner_why"] = aiqueue.owner(a)
    return rows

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
            ai = {"review": "a.review_state='needed'", "queued": "a.ai_state IN ('queued','working')", "ai": "a.ai_class='ai'", "human": "a.ai_class!='ai'", "reviewed": "a.review_state IN ('accepted','rejected')"}.get(q.get("ai"))
            if ai:
                where.append(ai)
            if q.get("q"):
                where.append("(a.title LIKE ? ESCAPE '\\' OR a.ref LIKE ? ESCAPE '\\' OR a.status_text LIKE ? ESCAPE '\\' OR e.name LIKE ? ESCAPE '\\' OR a.next_step LIKE ? ESCAPE '\\')")
                args += [_db.like(q["q"])] * 5
            sql = f"""SELECT {COLS} {FROM}
                      {'WHERE ' + ' AND '.join(where) if where else ''}
                      {_db.order_by(q, SORTS, "CASE a.status WHEN 'new' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, COALESCE(a.sent_date,'') DESC, a.ref", "a.ref")}
                      LIMIT 500"""
            rows = _decorate(con, [dict(r) for r in con.execute(sql, args)])
            if q.get("attention") == "1":
                rows = [r for r in rows if r["attention"]]
            if q.get("owner"):
                rows = [r for r in rows if r["owner"] == q["owner"]]
            if q.get("phase"):
                rows = [r for r in rows if r["phase"] == q["phase"]]
            counts = dict(con.execute("SELECT status, COUNT(*) FROM actions GROUP BY status").fetchall())
            allrows = _decorate(con, [dict(r) for r in con.execute(f"SELECT {COLS} {FROM}")])
            owners = {}
            for r in allrows:
                owners[r["owner"]] = owners.get(r["owner"], 0) + 1
            return 200, {"datastore": True, "rows": rows, "counts": counts, "owners": owners, "attention_count": sum(1 for r in allrows if r["attention"]), "ai": aiqueue.counts(con)}
        finally:
            con.close()

    def detail(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = con.execute(f"SELECT {COLS} {FROM} WHERE a.id=?", (m.group(1),)).fetchone()
            if r is None:
                return 404, {"error": "no such action"}
            a = _decorate(con, [dict(r)])[0]
            events = [dict(x) for x in con.execute("SELECT id,event_date,kind,summary,source_evidence,message_ref FROM action_events WHERE action_id=? ORDER BY event_date, rowid", (a["id"],))]
            subject = con.execute("SELECT subject_entity_id, to_entity_id FROM actions WHERE id=?", (a["id"],)).fetchone()
            rule = lifecycle.RULES.get(a["jurisdiction"])
            return 200, {"action": a, "events": events, "event_kinds": lifecycle.EVENT_KINDS, "subject_entity_id": subject[0], "to_entity_id": subject[1],
                         "rule": rule, "suggested_due": lifecycle.suggest_due(a["jurisdiction"], a["sent_date"]),
                         "suggested_due_extended": lifecycle.suggest_due(a["jurisdiction"], a["sent_date"], True), "jurisdictions": {k: v["label"] for k, v in lifecycle.RULES.items()}}
        finally:
            con.close()

    def _check(field, value):
        if value in (None, ""):
            return None
        kind = EDITABLE[field]
        if kind == "date" and lifecycle.parse(value) is None:
            raise ValueError(f"{field} must be a date like 2026-12-15")
        if kind == "basis" and value not in lifecycle.DUE_BASES:
            raise ValueError("due_basis must be one of " + ", ".join(lifecycle.DUE_BASES))
        if len(str(value)) > 2000:
            raise ValueError(f"{field} is too long")
        return str(value).strip()

    def edit(ctx, m, body, q=None):
        body = body or {}
        unknown = [k for k in body if k not in EDITABLE]
        if unknown or not body:
            return 400, {"error": "editable fields: " + ", ".join(EDITABLE)}
        try:
            vals = {k: _check(k, v) for k, v in body.items()}
        except ValueError as e:
            return 400, {"error": str(e)}
        if vals.get("title") == "":
            return 400, {"error": "title cannot be empty"}
        con = _db.rw(ctx)
        try:
            sets = ", ".join(f"{k}=?" for k in vals)
            cur = con.execute(f"UPDATE actions SET {sets}, updated=? WHERE id=?", [*(v if v is not None else ("" if EDITABLE[k] in ("text", "basis") else None) for k, v in vals.items()), store.today(), m.group(1)])
            con.commit()
            return (200, {"id": m.group(1), "saved": list(vals)}) if cur.rowcount else (404, {"error": "no such action"})
        finally:
            con.close()

    def add_event(ctx, m, body, q=None):
        body = body or {}
        kind, date = body.get("kind"), body.get("date") or store.today()
        if kind not in lifecycle.EVENT_KINDS:
            return 400, {"error": "kind must be one of " + ", ".join(lifecycle.EVENT_KINDS)}
        if lifecycle.parse(date) is None:
            return 400, {"error": "date must look like 2026-12-15"}
        summary = str(body.get("summary", ""))[:2000]
        con = _db.rw(ctx)
        try:
            eid = actions_mod.add_event(con, m.group(1), date, kind, summary, body.get("source_evidence", ""), body.get("message_ref", ""))
            if eid is None:
                return 404, {"error": "no such action"}
            con.commit()
            return 200, {"id": eid}
        finally:
            con.close()

    def delete_event(ctx, m, body, q=None):
        con = _db.rw(ctx)
        try:
            cur = con.execute("DELETE FROM action_events WHERE id=? AND action_id=?", (m.group(2), m.group(1)))
            con.commit()
            return (200, {"deleted": m.group(2)}) if cur.rowcount else (404, {"error": "no such event"})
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

    def set_ai_class(ctx, m, body, q=None):
        cls = (body or {}).get("class")
        if cls not in ("ai", "human"):
            return 400, {"error": "class must be ai or human"}
        con = _db.rw(ctx)
        try:
            n = aiqueue.set_class(con, m.group(1), cls)
            con.commit()
            return (200, {"id": m.group(1), "ai_class": cls}) if n else (404, {"error": "no such action"})
        finally:
            con.close()

    def hand_off(ctx, m, body, q=None):
        to = (body or {}).get("to")
        if to not in ("ai", "you"):
            return 400, {"error": "to must be ai or you"}
        con = _db.rw(ctx)
        try:
            row = con.execute("SELECT status, ai_state FROM actions WHERE id=?", (m.group(1),)).fetchone()
            if row is None:
                return 404, {"error": "no such action"}
            if to == "ai" and row[0] == "complete":
                return 400, {"error": "a complete task is not sent to the AI pass; reopen it first"}
            if to == "ai" and row[1] in ("queued", "working"):
                return 400, {"error": "the AI pass already has this task"}
            aiqueue.hand_off(con, m.group(1), to)
            con.execute("INSERT INTO action_events(id, action_id, event_date, kind, summary, created) VALUES (?,?,?,?,?,?)", (__import__("uuid").uuid4().hex, m.group(1), store.today(), "note", "Passed to the AI pass for another look" if to == "ai" else "Taken back by the investigator", aiqueue.now()))
            con.commit()
            return 200, {"id": m.group(1), "owner": "ai" if to == "ai" else "you"}
        finally:
            con.close()

    def review_ai(ctx, m, body, q=None):
        acc = (body or {}).get("accepted")
        if not isinstance(acc, bool):
            return 400, {"error": "send accepted: true or false"}
        con = _db.rw(ctx)
        try:
            row = con.execute("SELECT review_state FROM actions WHERE id=?", (m.group(1),)).fetchone()
            if row is None:
                return 404, {"error": "no such action"}
            if row[0] != "needed":
                return 400, {"error": "there is no AI result waiting for review on this action"}
            res = aiqueue.review(con, m.group(1), acc)
            con.commit()
            return 200, {"id": m.group(1), "review_state": res}
        finally:
            con.close()

    if _db.path(ctx).exists():
        store.connect(_db.path(ctx)).close()          # bring an older database up to date (new columns, events table)
    ID = r"([0-9a-f-]{36})"
    routes.add("GET", r"/api/actions", listing)
    routes.add("GET", rf"/api/actions/{ID}", detail)
    routes.add("PUT", rf"/api/actions/{ID}", edit)
    routes.add("POST", rf"/api/actions/{ID}/events", add_event)
    routes.add("DELETE", rf"/api/actions/{ID}/events/{ID}", delete_event)
    routes.add("PUT", rf"/api/actions/{ID}/status", set_status)
    routes.add("PUT", rf"/api/actions/{ID}/ai-class", set_ai_class)
    routes.add("PUT", rf"/api/actions/{ID}/hand-off", hand_off)
    routes.add("PUT", rf"/api/actions/{ID}/review", review_ai)
