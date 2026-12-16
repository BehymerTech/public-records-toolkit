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

def set_status(con, action_id, status, actor="", why=""):
    """A person sets a task's status (always manual). Putting a task on hold takes it out of the AI queue and stops it being flagged overdue; the history says who and why."""
    if status not in STATUSES:
        raise ValueError("status must be new, pending, complete, on hold or with agency")
    cur = con.execute("UPDATE actions SET status=?, status_basis='manual', updated=? WHERE id=?", (status, store.today(), action_id))
    if cur.rowcount:
        if status in PAUSED:
            con.execute("UPDATE actions SET ai_state='' WHERE id=? AND ai_state='queued'", (action_id,))
        why = f": {why.strip()[:300]}" if why.strip() else ""
        log(con, action_id, "Put on hold" + why if status == "on_hold" else "With an agency" + why if status == "with_agency" else f"Status set to {status}", actor)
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
