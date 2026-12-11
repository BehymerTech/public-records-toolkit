"""Finding lifecycle: change the status of one finding or many, keep the history. Standard library only.

Statuses are free text in the source files, so nothing here limits them; STANDARD is the set the Findings page offers first. A status set here is marked
manual (findings.status_manual = 1) so reloading the source file does not put the old value back, and every change is written to finding_history.
"""
from . import store

STANDARD = ("open", "watch", "verify", "pending", "recent", "resolved", "cleared", "closed", "historical")
MAX_BATCH = 500

def set_status(con, ids, status, how="ui"):
    """Set `status` on each finding id. Returns {"changed": n, "unchanged": n, "missing": [ids]}. A finding already at that status is left alone (no history row). The caller commits."""
    status = (status or "").strip()
    if not status or len(status) > 60:
        raise ValueError("a status is 1 to 60 characters")
    ids = list(dict.fromkeys(str(i) for i in ids))
    if not ids:
        raise ValueError("choose at least one finding")
    if len(ids) > MAX_BATCH:
        raise ValueError(f"at most {MAX_BATCH} findings at a time")
    out = {"changed": 0, "unchanged": 0, "missing": []}
    now = store.now() if hasattr(store, "now") else __import__("datetime").datetime.now().isoformat(timespec="seconds")
    for fid in ids:
        row = con.execute("SELECT status FROM findings WHERE id=?", (fid,)).fetchone()
        if row is None:
            out["missing"].append(fid); continue
        if row[0] == status:
            con.execute("UPDATE findings SET status_manual=1 WHERE id=?", (fid,)); out["unchanged"] += 1; continue
        con.execute("UPDATE findings SET status=?, status_manual=1, updated=? WHERE id=?", (status, store.today(), fid))
        con.execute("INSERT INTO finding_history(id,finding_id,changed_at,old_status,new_status,how) VALUES (?,?,?,?,?,?)", (store.new_id(), fid, now, row[0], status, how))
        out["changed"] += 1
    return out

def history(con, finding_id):
    return [dict(zip(("changed_at", "old_status", "new_status", "how"), r)) for r in con.execute(
        "SELECT changed_at, old_status, new_status, how FROM finding_history WHERE finding_id=? ORDER BY changed_at DESC, rowid DESC", (finding_id,))]
