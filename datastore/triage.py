"""Triage workflow helpers: the audit trail, assignment, urgency and saved filters. Standard library only.
Every hand-off, review, assignment and status change is written to the task's history (action_events, kind 'note') with the username that made it,
so "who did what, when" is answered from the database."""
import json
from . import store

PRIORITIES = ("critical", "high", "medium", "low")

def log(con, action_id, summary, actor=""):
    """One line in a task's history, attributed. Returns the event id."""
    eid = store.new_id()
    con.execute("INSERT INTO action_events(id,action_id,event_date,kind,summary,created,actor) VALUES (?,?,?,?,?,?,?)",
                (eid, action_id, store.today(), "note", summary[:2000], store.today(), actor or ""))
    return eid

STATUSES = ("new", "pending", "complete", "on_hold", "with_agency")
PAUSED = ("on_hold", "with_agency")                  # parked on purpose: out of the AI queue, never flagged overdue or stale

WITH_PARENT = "Completed with its parent task "        # the history line a cascade writes, followed by "<ref> (was <status>)"

def descendants(con, action_id):
    """Every sub-task under a task, at any depth (ids, parents before their own sub-tasks)."""
    out, todo, seen = [], [action_id], {action_id}
    while todo:
        cur = todo.pop(0)
        for (c,) in con.execute("SELECT id FROM actions WHERE parent_id=? ORDER BY ref", (cur,)):
            if c not in seen:
                seen.add(c); out.append(c); todo.append(c)
    return out

def set_status(con, action_id, status, actor="", why=""):
    """A person sets a task's status (always manual). Putting a task on hold takes it out of the AI queue and stops it being flagged overdue; the history says who and why.
    Completing a task completes every open sub-task under it, each noting the parent and the status it had; opening the parent again puts those sub-tasks back as they were
    (sub-tasks closed on their own stay closed)."""
    if status not in STATUSES:
        raise ValueError("status must be new, pending, complete, on hold or with agency")
    was = (con.execute("SELECT status FROM actions WHERE id=?", (action_id,)).fetchone() or ("",))[0]
    cur = con.execute("UPDATE actions SET status=?, status_basis='manual', updated=? WHERE id=?", (status, store.today(), action_id))
    if cur.rowcount:
        if status in PAUSED:
            con.execute("UPDATE actions SET ai_state='' WHERE id=? AND ai_state='queued'", (action_id,))
        why = f": {why.strip()[:300]}" if why.strip() else ""
        log(con, action_id, "Put on hold" + why if status == "on_hold" else "With an agency" + why if status == "with_agency" else f"Status set to {status}", actor)
        ref = con.execute("SELECT ref FROM actions WHERE id=?", (action_id,)).fetchone()[0]
        if status == "complete" and was != "complete":
            for c in descendants(con, action_id):
                st = con.execute("SELECT status FROM actions WHERE id=?", (c,)).fetchone()[0]
                if st != "complete":
                    con.execute("UPDATE actions SET status='complete', status_basis='manual', updated=?, ai_state=CASE WHEN ai_state='queued' THEN '' ELSE ai_state END WHERE id=?", (store.today(), c))
                    log(con, c, f"{WITH_PARENT}{ref} (was {st})", actor)
        elif was == "complete" and status != "complete":
            for c in descendants(con, action_id):
                last = con.execute("SELECT summary FROM action_events WHERE action_id=? ORDER BY created DESC, rowid DESC LIMIT 1", (c,)).fetchone()
                st = con.execute("SELECT status FROM actions WHERE id=?", (c,)).fetchone()[0]
                prefix = f"{WITH_PARENT}{ref} (was "
                if st == "complete" and last and last[0].startswith(prefix) and last[0].endswith(")"):
                    back = last[0][len(prefix):-1]
                    if back in STATUSES:
                        con.execute("UPDATE actions SET status=?, updated=? WHERE id=?", (back, store.today(), c))
                        log(con, c, f"Reopened with its parent task {ref} (back to {back})", actor)
    return cur.rowcount == 1

def assign(con, action_id, username, actor=""):
    """Give a task to a person ('' to unassign). Returns False when the task does not exist."""
    old = con.execute("SELECT assignee FROM actions WHERE id=?", (action_id,)).fetchone()
    if old is None:
        return False
    if old[0] == (username or ""):
        return True
    con.execute("UPDATE actions SET assignee=?, updated=? WHERE id=?", (username or "", store.today(), action_id))
    log(con, action_id, f"Assigned to {username}" if username else "Unassigned", actor)
    return True

def find_task(con, key):
    """A task's id from its id or its reference (e.g. '33' or 'OUT-1216-RCS'). A reference used by two task lists is refused as ambiguous."""
    key = str(key or "").strip()
    if not key:
        return None
    if con.execute("SELECT 1 FROM actions WHERE id=?", (key,)).fetchone():
        return key
    ids = [r[0] for r in con.execute("SELECT id FROM actions WHERE ref=?", (key,))]
    if len(ids) > 1:
        raise ValueError(f"{len(ids)} tasks have the reference {key}: pick the task from the suggestions")
    if not ids:
        raise ValueError(f"no task has the reference {key}")
    return ids[0]

def set_parent(con, action_id, parent_id, actor=""):
    """Track a task under another one (a sub-task), or take it out (parent_id None or ''). Sub-tasks may have their own, but never in a loop.
    Both tasks' histories say what happened. Returns False when the task does not exist."""
    row = con.execute("SELECT ref, parent_id FROM actions WHERE id=?", (action_id,)).fetchone()
    if row is None:
        return False
    parent_id = parent_id or None
    if parent_id == row[1]:
        return True
    if parent_id:
        p = con.execute("SELECT ref FROM actions WHERE id=?", (parent_id,)).fetchone()
        if p is None:
            raise ValueError("no such parent task")
        cur, seen = parent_id, set()
        while cur:                                                      # walk up from the new parent: reaching this task would make a loop
            if cur == action_id:
                raise ValueError(f"{p[0]} is this task or one of its sub-tasks: it cannot also be its parent")
            if cur in seen:
                break
            seen.add(cur)
            cur = (con.execute("SELECT parent_id FROM actions WHERE id=?", (cur,)).fetchone() or (None,))[0]
    old_ref = con.execute("SELECT ref FROM actions WHERE id=?", (row[1],)).fetchone() if row[1] else None
    con.execute("UPDATE actions SET parent_id=?, updated=? WHERE id=?", (parent_id, store.today(), action_id))
    if old_ref:
        log(con, action_id, f"Taken out of {old_ref[0]}", actor)
        log(con, row[1], f"Sub-task {row[0]} taken out", actor)
    if parent_id:
        log(con, action_id, f"Tracked under {p[0]}", actor)
        log(con, parent_id, f"Sub-task added: {row[0]}", actor)
    return True

def set_priority(con, action_id, priority, actor=""):
    if priority not in PRIORITIES + ("",):
        raise ValueError("priority must be critical, high, medium, low or empty")
    cur = con.execute("UPDATE actions SET priority=?, updated=? WHERE id=?", (priority, store.today(), action_id))
    if cur.rowcount:
        log(con, action_id, f"Priority set to {priority}" if priority else "Priority back to automatic", actor)
    return cur.rowcount == 1

def urgency(a, today):
    """('critical'|'high'|'medium'|'low', why). A person's override wins. Otherwise: overdue is critical; a flag from the lifecycle rules (a reply is owed, no activity)
    or a due date within a week is high; an AI result waiting for review is medium; the rest is low. Complete tasks are always low."""
    if a.get("status") in ("complete",) + PAUSED:
        return "low", {"complete": "complete", "on_hold": "on hold", "with_agency": "with an agency"}[a["status"]]
    if a.get("priority") in PRIORITIES:
        return a["priority"], "set by a person"
    due = a.get("due_date")
    if due and due < today:
        return "critical", f"overdue since {due}"
    if a.get("attention"):
        return "high", a["attention"][0]
    if due and due >= today and _within_week(due, today):
        return "high", f"due {due}"
    if a.get("review_state") == "needed":
        return "medium", "an AI result is waiting for review"
    return "low", ""

def _within_week(due, today):
    import datetime
    try:
        return (datetime.date.fromisoformat(due[:10]) - datetime.date.fromisoformat(today[:10])).days <= 7
    except ValueError:
        return False

def save_filter(con, owner, page, name, params):
    name = (name or "").strip()[:60]
    if not name:
        raise ValueError("give the filter a name")
    con.execute("DELETE FROM saved_filters WHERE owner=? AND page=? AND name=?", (owner, page, name))
    fid = store.new_id()
    con.execute("INSERT INTO saved_filters(id,owner,page,name,params,created) VALUES (?,?,?,?,?,?)", (fid, owner, page, name, json.dumps(params)[:2000], store.today()))
    return fid

def list_filters(con, owner, page):
    return [{"id": r[0], "name": r[1], "params": json.loads(r[2] or "{}")} for r in con.execute("SELECT id,name,params FROM saved_filters WHERE owner=? AND page=? ORDER BY name", (owner, page))]

def delete_filter(con, owner, filter_id):
    return con.execute("DELETE FROM saved_filters WHERE id=? AND owner=?", (filter_id, owner)).rowcount == 1
