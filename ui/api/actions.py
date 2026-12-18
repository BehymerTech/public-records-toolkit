"""API for the Actions page: list with lifecycle (due, age, who moves next), one action with its events, edit lifecycle
fields, record an event, confirm a status (marks it manual)."""
import datetime
from datastore import actions as actions_mod, aiqueue, enrich, lifecycle, store, triage
from . import _db
from .. import who

STATUSES = ("new", "pending", "complete", "on_hold", "with_agency")
KINDS = ("records_request", "outreach", "draft", "follow_up")
EDITABLE = {"due_date": "date", "due_basis": "basis", "jurisdiction": "text", "next_step": "text", "last_contact": "date",
            "closed_date": "date", "portal_ref": "text", "thread_ref": "text", "title": "text", "status_text": "text"}

SORTS = {"created": "COALESCE(a.created,'')", "ref": "(CASE WHEN a.ref GLOB '[0-9]*' THEN '0' ELSE substr(a.ref,1,1) END || printf('%06d', CAST(ltrim(a.ref,'ABCDEFGHIJKLMNOPQRSTUVWXYZ') AS INTEGER)))", "kind": "a.kind", "title": "a.title COLLATE NOCASE", "to": "e.name COLLATE NOCASE", "sent": "a.sent_date",
         "due": "a.due_date", "urgency": "CASE a.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END", "status": "CASE a.status WHEN 'new' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END", "evidence": "a.source_evidence"}

COLS = """a.id,a.ref,a.kind,a.title,e.name AS to_name,s.name AS subject_name,a.sent_date,a.status,a.status_text,
          a.status_basis,a.thread_ref,a.source_evidence,a.updated,a.loaded_from,a.due_date,a.due_basis,a.jurisdiction,a.next_step,
          a.last_contact,a.closed_date,a.portal_ref,a.ai_class,a.ai_class_basis,a.ai_state,a.ai_result,a.ai_at,a.review_state,a.assignee,a.priority,
          a.parent_id,a.created,p.ref AS parent_ref,p.title AS parent_title,(SELECT COUNT(*) FROM actions c WHERE c.parent_id=a.id) AS child_count"""
FROM = "FROM actions a LEFT JOIN entities e ON e.id=a.to_entity_id LEFT JOIN entities s ON s.id=a.subject_entity_id LEFT JOIN actions p ON p.id=a.parent_id"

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
        a["urgency"], a["urgency_why"] = triage.urgency(a, _today().isoformat())
    return rows

def _sub_changes(con, action_id):
    """The changes still waiting for approval on a task's sub-tasks (any depth), each marked with the sub-task it belongs to, so a parent shows them in one list."""
    kids = triage.descendants(con, action_id)
    if not kids:
        return []
    refs = dict(con.execute(f"SELECT id, ref FROM actions WHERE id IN ({','.join('?' * len(kids))})", kids))
    out = []
    for kid, rows in enrich.for_actions(con, kids).items():
        for c in rows:
            if c["status"] == "proposed":
                out.append({**c, "from_ref": refs.get(kid, ""), "from_id": kid})
    return out


def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "counts": {}}
        try:
            where, args = [], []
            sts = [x for x in (q.get("status") or "").split(",") if x in STATUSES]          # several allowed: status=new,pending
            if sts:
                where.append(f"a.status IN ({','.join('?' * len(sts))})"); args += sts
            kds = [x for x in (q.get("kind") or "").split(",") if x in KINDS]
            if kds:
                where.append(f"a.kind IN ({','.join('?' * len(kds))})"); args += kds
            ai = {"review": "a.review_state='needed' AND a.status!='complete'", "queued": "a.ai_state IN ('queued','working')", "ai": "a.ai_class='ai'", "human": "a.ai_class!='ai'", "reviewed": "a.review_state IN ('accepted','rejected')"}.get(q.get("ai"))
            if ai:
                where.append(ai)
            if q.get("parent") == "none":
                where.append("a.parent_id IS NULL")
            elif q.get("parent"):
                where.append("a.parent_id=?"); args.append(q["parent"])
            if q.get("q"):
                where.append("(a.title LIKE ? ESCAPE '\\' OR a.ref LIKE ? ESCAPE '\\' OR a.status_text LIKE ? ESCAPE '\\' OR e.name LIKE ? ESCAPE '\\' OR a.next_step LIKE ? ESCAPE '\\')")
                args += [_db.like(q["q"])] * 5
            sql = f"""SELECT {COLS} {FROM}
                      {'WHERE ' + ' AND '.join(where) if where else ''}
                      {_db.order_by(q, SORTS, "CASE a.status WHEN 'new' THEN 0 WHEN 'pending' THEN 1 WHEN 'with_agency' THEN 2 WHEN 'on_hold' THEN 3 ELSE 4 END, COALESCE(a.sent_date,'') DESC, a.ref", "a.ref")}
                      LIMIT 500"""
            rows = _decorate(con, [dict(r) for r in con.execute(sql, args)])
            if q.get("attention") == "1":
                rows = [r for r in rows if r["attention"]]
            ch = enrich.for_actions(con, [r["id"] for r in rows])
            for r in rows:
                r["changes"] = ch.get(r["id"], []) + (_sub_changes(con, r["id"]) if r.get("child_count") else [])
            if q.get("owner"):
                rows = [r for r in rows if r["owner"] == q["owner"]]
            if q.get("assignee"):                                    # a username, or "me" for the signed-in person, or "none"
                want = {who.name() if x == "me" else ("" if x == "none" else x) for x in q["assignee"].split(",")}     # several: "me,none" = mine or unassigned
                rows = [r for r in rows if r["assignee"] in want]
            if q.get("urgency") in triage.PRIORITIES:
                rows = [r for r in rows if r["urgency"] == q["urgency"]]
            if q.get("phase"):
                rows = [r for r in rows if r["phase"] == q["phase"]]
            counts = dict(con.execute("SELECT status, COUNT(*) FROM actions GROUP BY status").fetchall())
            allrows = _decorate(con, [dict(r) for r in con.execute(f"SELECT {COLS} {FROM}")])
            owners = {}
            for r in allrows:
                owners[r["owner"]] = owners.get(r["owner"], 0) + 1
            me = who.name()
            tiles = {"queue": sum(1 for r in allrows if r["owner"] == "you"),                          # the triage queue: every task waiting on an investigator, assigned or not
                     "unassigned": sum(1 for r in allrows if r["owner"] == "you" and not r["assignee"]),
                     "mine": sum(1 for r in allrows if r["owner"] == "you" and me and r["assignee"] == me),   # assigned to the signed-in investigator
                     "review": sum(1 for r in allrows if r["review_state"] == "needed" and r["status"] != "complete"),      # a closed task's unread write-up is kept, not waiting
                     "critical": sum(1 for r in allrows if r["urgency"] == "critical" and r["status"] != "complete"), "high": sum(1 for r in allrows if r["urgency"] == "high" and r["status"] != "complete")}
            return 200, {"datastore": True, "rows": rows, "counts": counts, "owners": owners, "tiles": tiles, "me": me, "attention_count": sum(1 for r in allrows if r["attention"]), "ai": aiqueue.counts(con)}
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
            events = [dict(x) for x in con.execute("SELECT id,event_date,kind,summary,source_evidence,message_ref,actor FROM action_events WHERE action_id=? ORDER BY event_date, rowid", (a["id"],))]
            subject = con.execute("SELECT subject_entity_id, to_entity_id FROM actions WHERE id=?", (a["id"],)).fetchone()
            rule = lifecycle.RULES.get(a["jurisdiction"])
            children = _decorate(con, [dict(x) for x in con.execute(f"SELECT {COLS} {FROM} WHERE a.parent_id=? ORDER BY COALESCE(a.sent_date,''), a.ref", (a["id"],))])
            return 200, {"action": a, "events": events, "children": children, "event_kinds": lifecycle.EVENT_KINDS, "subject_entity_id": subject[0], "to_entity_id": subject[1],
                         "rule": rule, "suggested_due": lifecycle.suggest_due(a["jurisdiction"], a["sent_date"]),
                         "suggested_due_extended": lifecycle.suggest_due(a["jurisdiction"], a["sent_date"], True), "jurisdictions": {k: v["label"] for k, v in lifecycle.RULES.items()},
                         "changes_waiting": con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE action_id=? AND status='proposed'", (a["id"],)).fetchone()[0] + len(_sub_changes(con, a["id"]))}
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
            con.execute("UPDATE action_events SET actor=? WHERE id=?", (who.name(), eid))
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
            return 400, {"error": "status must be new, pending, complete, on_hold or with_agency"}
        if not _db.path(ctx).exists():
            return 404, {"error": "no datastore"}
        con = _db.rw(ctx)
        try:
            ok = triage.set_status(con, m.group(1), status, who.name(), str((body or {}).get("why") or ""))
            con.commit()
            if not ok:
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
            if to == "ai" and row[0] in ("complete", "on_hold", "with_agency"):
                return 400, {"error": "a task that is complete or on hold is not sent to the AI pass; reopen it first"}
            if to == "ai" and row[1] in ("queued", "working"):
                return 400, {"error": "the AI pass already has this task"}
            aiqueue.hand_off(con, m.group(1), to, who.name())
            con.commit()
            return 200, {"id": m.group(1), "owner": "ai" if to == "ai" else "you"}
        finally:
            con.close()

    def assign(ctx, m, body, q=None):
        to = str((body or {}).get("assignee", "")).strip().lower()
        if to == "me":
            to = who.name()
        from datastore import users
        if to and users.count(ctx.case_dir) and to not in {u["username"] for u in users.listing(ctx.case_dir) if not u["disabled"]}:
            return 400, {"error": "no such user"}
        con = _db.rw(ctx)
        try:
            if not triage.assign(con, m.group(1), to, who.name()):
                return 404, {"error": "no such action"}
            con.commit()
            return 200, {"id": m.group(1), "assignee": to}
        finally:
            con.close()

    def priority(ctx, m, body, q=None):
        con = _db.rw(ctx)
        try:
            try:
                ok = triage.set_priority(con, m.group(1), str((body or {}).get("priority", "")), who.name())
            except ValueError as e:
                return 400, {"error": str(e)}
            con.commit()
            return (200, {"id": m.group(1)}) if ok else (404, {"error": "no such action"})
        finally:
            con.close()

    def bulk(ctx, m, body, q=None):
        """One operation over several tasks: hand-off-ai, take-back, assign, status, priority, accept (an AI result waiting), reject."""
        b = body or {}
        ids, op, val = b.get("ids"), b.get("op"), b.get("value", "")
        if not isinstance(ids, list) or not ids or len(ids) > 200 or not all(isinstance(i, str) for i in ids):
            return 400, {"error": "choose between 1 and 200 tasks"}
        if op not in ("hand-off-ai", "take-back", "assign", "status", "priority", "accept", "reject", "approve-changes", "dismiss-changes", "accept-all", "parent"):
            return 400, {"error": "unknown operation"}
        if op == "status" and val not in STATUSES:
            return 400, {"error": "status must be new, pending, complete, on_hold or with_agency"}
        me = who.name()
        if op == "assign" and val == "me":
            val = me
        con = _db.rw(ctx)
        done, skipped = 0, []
        try:
            if op == "parent":                                 # put the ticked tasks under one task (value: its id or ref; '' takes them out)
                try: val = triage.find_task(con, val) or ""
                except ValueError as e: return 400, {"error": str(e)}
            for i in ids:
                row = con.execute("SELECT ref, status, ai_state, review_state FROM actions WHERE id=?", (i,)).fetchone()
                if row is None:
                    continue
                ok = False
                if op == "hand-off-ai":
                    ok = row[1] not in ("complete", "on_hold", "with_agency") and row[2] not in ("queued", "working") and aiqueue.hand_off(con, i, "ai", me)
                elif op == "take-back":
                    ok = aiqueue.hand_off(con, i, "you", me)
                elif op == "assign":
                    ok = triage.assign(con, i, val, me)
                elif op == "status":
                    ok = triage.set_status(con, i, val, me, str(b.get("why") or ""))
                elif op == "parent":
                    if i == val: skipped.append(row[0]); continue
                    try: ok = triage.set_parent(con, i, val, me)
                    except ValueError as e: return 400, {"error": f"{row[0]}: {e}"}
                elif op == "priority":
                    try: ok = triage.set_priority(con, i, str(val), me)
                    except ValueError as e: return 400, {"error": str(e)}
                elif op in ("approve-changes", "dismiss-changes"):         # a parent's own changes and those waiting on its sub-tasks
                    ids2 = enrich.verified_proposed(con, [i] + triage.descendants(con, i))
                    r2 = enrich.bulk(con, ids2, "apply" if op == "approve-changes" else "dismiss", me)
                    ok = r2["done"] > 0
                elif op == "accept-all":                         # approve every verified change on the task, then accept the AI's write-up
                    r2 = enrich.bulk(con, enrich.verified_proposed(con, [i] + triage.descendants(con, i)), "apply", me)
                    acc = row[3] == "needed" and aiqueue.review(con, i, True, me, "", "") is not None
                    ok = r2["done"] > 0 or acc
                elif op in ("accept", "reject") and row[3] == "needed":
                    ok = aiqueue.review(con, i, op == "accept", me, str(b.get("comment") or ""), b.get("then") or "") is not None
                if ok: done += 1
                else: skipped.append(row[0])
            con.commit()
            return 200, {"done": done, "skipped": skipped}
        finally:
            con.close()

    def filters_list(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            return 200, triage.list_filters(con, who.name(), "triage")
        finally:
            con.close()

    def filters_save(ctx, m, body, q=None):
        b = body or {}
        params = {k: str(v)[:80] for k, v in (b.get("params") or {}).items() if k in ("status", "kind", "q", "ai", "owner", "assignee", "urgency", "attention", "phase", "sort", "dir")}
        con = _db.rw(ctx)
        try:
            try:
                fid = triage.save_filter(con, who.name(), "triage", b.get("name"), params)
            except ValueError as e:
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"id": fid}
        finally:
            con.close()

    def filters_delete(ctx, m, body, q=None):
        con = _db.rw(ctx)
        try:
            ok = triage.delete_filter(con, who.name(), m.group(1))
            con.commit()
            return (200, {"deleted": m.group(1)}) if ok else (404, {"error": "no such saved filter"})
        finally:
            con.close()

    def change(ctx, m, body, q=None):
        """A person's decision on a change the AI pass proposed or made: apply (a proposed one), dismiss (a proposed one) or undo (an applied one)."""
        act = (body or {}).get("action")
        if act not in ("apply", "dismiss", "undo"):
            return 400, {"error": "action must be apply, dismiss or undo"}
        con = _db.rw(ctx)
        try:
            if act == "apply":
                create = (body or {}).get("create")
                create = {k: v for k, v in create.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(create, dict) else None
                use = (body or {}).get("use")
                use = {k: v for k, v in use.items() if isinstance(k, str) and isinstance(v, str) and len(v) == 36} if isinstance(use, dict) else None
                ok, why = enrich.apply(con, m.group(1), who.name(), create=create, use=use)
                if not ok:
                    return 400, {"error": why}
                if why:
                    con.commit()
                    return 200, {"id": m.group(1), "action": act, "note": why}
            elif not (enrich.dismiss if act == "dismiss" else enrich.undo)(con, m.group(1), who.name()):
                return 400, {"error": "nothing to " + act}
            con.commit()
            return 200, {"id": m.group(1), "action": act}
        finally:
            con.close()

    def changes_of(ctx, m, body, q=None):
        """The AI pass's changes on one task (so the page can refresh just that block after a decision)."""
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            return 200, enrich.for_actions(con, [m.group(1)]).get(m.group(1), []) + _sub_changes(con, m.group(1))
        finally:
            con.close()

    def changes_bulk(ctx, m, body, q=None):
        """Approve (or dismiss) many proposed changes at once: by `ids`, or `action_ids` (every verified proposal on those tasks), or `all: true` (every verified proposal)."""
        b = body or {}
        act = b.get("action")
        if act not in ("apply", "dismiss"):
            return 400, {"error": "action must be apply or dismiss"}
        con = _db.rw(ctx)
        try:
            if isinstance(b.get("ids"), list):
                ids = [str(i) for i in b["ids"]][:500]
            elif isinstance(b.get("action_ids"), list):
                ids = enrich.verified_proposed(con, [str(i) for i in b["action_ids"]][:500])
            elif b.get("all") is True:
                ids = enrich.verified_proposed(con)
            else:
                return 400, {"error": "send ids, action_ids or all"}
            out = enrich.bulk(con, ids, act, who.name())
            con.commit()
            return 200, out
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
            res = aiqueue.review(con, m.group(1), acc, who.name(), str((body or {}).get("comment") or ""), (body or {}).get("then") or "")
            con.commit()
            return 200, {"id": m.group(1), "review_state": res}
        finally:
            con.close()

    if _db.path(ctx).exists():
        store.connect(_db.path(ctx)).close()          # bring an older database up to date (new columns, events table)
    ID = r"([0-9a-f-]{36})"
    def agencies(ctx, m, body, q=None):
        """Organizations to suggest when a task is marked With agency: those already used as a recipient first (most used first), then any name match."""
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"rows": []}
        try:
            term = str(q.get("q") or "").strip()[:100]
            cond, args = ("AND e.name LIKE ? ESCAPE '\\'", [_db.like(term)]) if term else ("", [])
            rows = con.execute(f"""SELECT e.id, e.name, COUNT(a.id) AS n FROM entities e LEFT JOIN actions a ON a.to_entity_id=e.id
                                  WHERE e.type='Business' {cond} GROUP BY e.id {'' if term else 'HAVING n>0'}
                                  ORDER BY n DESC, e.name COLLATE NOCASE LIMIT 20""", args).fetchall()
            return 200, {"rows": [dict(r) for r in rows]}
        finally:
            con.close()

    def set_parent(ctx, m, body, q=None):
        """Track this task under another ({"parent": id or ref}), or take it out ({"parent": ""})."""
        con = _db.rw(ctx)
        try:
            try:
                pid = triage.find_task(con, (body or {}).get("parent"))
                if not triage.set_parent(con, m.group(1), pid, who.name()):
                    return 404, {"error": "no such action"}
            except ValueError as e:
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"ok": True, "parent_id": pid}
        finally:
            con.close()

    def add_child(ctx, m, body, q=None):
        """Put another task (its id or ref in {"child": ...}) under this one."""
        con = _db.rw(ctx)
        try:
            try:
                cid = triage.find_task(con, (body or {}).get("child"))
                if not cid:
                    return 400, {"error": "say which task goes under this one"}
                if not con.execute("SELECT 1 FROM actions WHERE id=?", (m.group(1),)).fetchone():
                    return 404, {"error": "no such action"}
                triage.set_parent(con, cid, m.group(1), who.name())
            except ValueError as e:
                return 400, {"error": str(e)}
            con.commit()
            return 200, {"ok": True, "child_id": cid}
        finally:
            con.close()

    def suggest(ctx, m, body, q=None):
        """Tasks to offer when choosing a parent task: matches on reference or title; open tasks and existing parents first."""
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"rows": []}
        try:
            term = str(q.get("q") or "").strip()[:100]
            cond, args = ("WHERE (a.ref LIKE ? ESCAPE '\\' OR a.title LIKE ? ESCAPE '\\')", [_db.like(term)] * 2) if term else ("", [])
            rows = con.execute(f"""SELECT a.id, a.ref, a.title, a.status, (SELECT COUNT(*) FROM actions c WHERE c.parent_id=a.id) AS n FROM actions a {cond}
                                  ORDER BY n>0 DESC, a.status='complete', COALESCE(a.updated,'') DESC LIMIT 20""", args).fetchall()
            dup = {r[0] for r in con.execute("SELECT ref FROM actions GROUP BY ref HAVING COUNT(*)>1")}
            return 200, {"rows": [dict(r, ambiguous=r["ref"] in dup) for r in rows]}
        finally:
            con.close()

    routes.add("GET", r"/api/actions/suggest", suggest)
    routes.add("PUT", rf"/api/actions/{ID}/parent", set_parent)
    routes.add("POST", rf"/api/actions/{ID}/children", add_child)
    routes.add("GET", r"/api/actions/agencies", agencies)
    routes.add("GET", r"/api/actions", listing)
    routes.add("GET", rf"/api/actions/{ID}", detail)
    routes.add("PUT", rf"/api/actions/{ID}", edit)
    routes.add("POST", rf"/api/actions/{ID}/events", add_event)
    routes.add("DELETE", rf"/api/actions/{ID}/events/{ID}", delete_event)
    routes.add("PUT", rf"/api/actions/{ID}/status", set_status)
    routes.add("PUT", rf"/api/actions/{ID}/ai-class", set_ai_class)
    routes.add("PUT", rf"/api/actions/{ID}/hand-off", hand_off)
    routes.add("PUT", rf"/api/actions/{ID}/assign", assign)
    routes.add("PUT", rf"/api/enrichments/{ID}", change)
    routes.add("GET", rf"/api/actions/{ID}/changes", changes_of)
    routes.add("POST", r"/api/enrichments/bulk", changes_bulk)
    routes.add("PUT", rf"/api/actions/{ID}/priority", priority)
    routes.add("POST", r"/api/actions/bulk", bulk)
    routes.add("GET", r"/api/triage/filters", filters_list)
    routes.add("POST", r"/api/triage/filters", filters_save)
    routes.add("DELETE", rf"/api/triage/filters/{ID}", filters_delete)
    routes.add("PUT", rf"/api/actions/{ID}/review", review_ai)
