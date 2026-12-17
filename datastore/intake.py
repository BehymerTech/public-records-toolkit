"""New records a source created on its own, held for a person to look over in one list. Standard library only.

A connector or a dropped file can bring in names the case has never seen: a broad IRS search lists dozens of organizations, a pay table read as "Last, First"
turns "Riverton, OH" into a person. Each such record is created as before (its facts are kept with it), but it is also listed here as *proposed*, and one Triage
task, NEW-RECORDS, says how many wait. Until a person keeps it, a proposed record:
  - is not checked against the IRS lists (bizflow.auto),
  - is not looked for in later documents (the runner's mention index),
  - opens no identity-check task (that runs when it is kept).
Kept: it becomes an ordinary record. Removed: it is deleted with its own facts (edit.delete_entity logs them), and the derived employment connection a pay
record gave it goes with it; a record anything else now depends on (a finding, a link a person made, a task) is refused and stays for a person to sort out.

A record found by an official identifier (a state educator ID) is never held: the identifier says who it is. An organization's EIN, copied into
the official ID by store.add_fact, does not count: a tax list found by name can still be the wrong organization."""
import sqlite3
from . import store

REF = "NEW-RECORDS"
_DERIVED_LINK = "basis LIKE '%: latest record %'"            # employment.py's connection from pay records: recomputed from facts, so it goes with them

def _ensure(con):
    con.execute("""CREATE TABLE IF NOT EXISTS new_records(entity_id TEXT PRIMARY KEY, created TEXT, source TEXT, ev_id TEXT, status TEXT DEFAULT 'proposed',
                   decided TEXT DEFAULT '', actor TEXT DEFAULT '', name TEXT DEFAULT '', type TEXT DEFAULT '')""")

def mark(con):
    """Where entity creation stands now; pass it to note_created after a source has loaded."""
    return con.execute("SELECT COALESCE(MAX(rowid), 0) FROM entities").fetchone()[0]

def note_created(con, before, source, ev_id=""):
    """List the records created since `before` (from mark) as proposed and bring the NEW-RECORDS task up to date. Returns how many were listed."""
    _ensure(con)
    n = 0
    for eid, name, typ in con.execute("SELECT id, name, type FROM entities WHERE rowid>? AND type IN ('Person','Business')", (before,)).fetchall():
        if con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='state_id' AND COALESCE(note,'')<>?", (eid, store.EIN_NOTE)).fetchone():   # an EIN copied in as the official ID does not count: a name match on a tax list still needs a look
            continue
        n += con.execute("INSERT OR IGNORE INTO new_records(entity_id,created,source,ev_id,name,type) VALUES (?,?,?,?,?,?)",
                         (eid, store.today(), source, ev_id, name, typ)).rowcount
    if n:
        refresh_task(con)
    return n

def proposed(con):
    """Ids of records still waiting for a person."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='new_records'").fetchone():
        return set()
    return {r[0] for r in con.execute("SELECT entity_id FROM new_records WHERE status='proposed'")}

def hints(con, eid, name, typ):
    """Why a record may not belong: [text]. Empty when nothing stands out."""
    from .names import not_a_person_name
    out = []
    if typ == "Person":
        why = not_a_person_name(name)
        if why:
            out.append(f"probably not a person: {why}")
        try:
            from . import duplicates
            near = duplicates.near_matches(con, eid)
        except Exception:
            near = []
        for oid, reason, _ in near[:2]:
            r = con.execute("SELECT name FROM entities WHERE id=?", (oid,)).fetchone()
            if r:
                out.append(f"close to {r[0]} ({reason})")
    key = con.execute("SELECT name_key FROM entities WHERE id=?", (eid,)).fetchone()
    for (other,) in con.execute("SELECT name FROM entities WHERE id!=? AND (lower(name)=lower(?) OR (name_key!='' AND name_key=?)) LIMIT 2", (eid, name, key[0] if key else "")):
        out.append(f"same name as an existing record: {other}")
    if typ == "Business":
        from .bizflow import core
        mine = core(name)
        for oid, other in con.execute("SELECT id, name FROM entities WHERE type='Business' AND id!=?", (eid,)).fetchall():
            if mine and core(other) == mine and other.lower() != name.lower():
                out.append(f"same name as an existing record: {other}")
                break
    return out

def pending(con):
    """The records waiting, newest first, each with what it came from, its facts and hints: [{id, name, type, source, ev_id, ev_title, created, facts, sample, hints}]."""
    _ensure(con)
    out = []
    for eid, src, ev, created in con.execute("SELECT entity_id, source, ev_id, created FROM new_records WHERE status='proposed' ORDER BY created DESC, ev_id DESC, name").fetchall():
        e = con.execute("SELECT name, type FROM entities WHERE id=?", (eid,)).fetchone()
        if e is None:
            con.execute("UPDATE new_records SET status='removed', decided=?, actor='(deleted elsewhere)' WHERE entity_id=?", (store.today(), eid))
            continue
        facts = con.execute("SELECT field, value FROM facts WHERE entity_id=? ORDER BY CASE field WHEN 'mention' THEN 1 ELSE 0 END, field LIMIT 3", (eid,)).fetchall()
        n = con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (eid,)).fetchone()[0]
        t = con.execute("SELECT title FROM evidence WHERE ev_id=?", (ev,)).fetchone() if ev else None
        out.append({"id": eid, "name": e[0], "type": e[1], "source": src, "ev_id": ev, "ev_title": t[0] if t else "", "created": created, "facts": n,
                    "sample": [f"{f}: {str(v)[:80]}" for f, v in facts], "hints": hints(con, eid, e[0], e[1])})
    return out

def _remove_one(con, eid):
    from . import edit
    con.execute(f"DELETE FROM links WHERE (a_entity_id=?1 OR b_entity_id=?1) AND {_DERIVED_LINK}", (eid,))
    return edit.delete_entity(con, eid)

def decide(con, ids, decision, actor=""):
    """keep or remove each listed record. Returns {"kept", "removed", "refused": [{"name", "why"}]}."""
    if decision not in ("keep", "remove"):
        raise ValueError("decision must be keep or remove")
    _ensure(con)
    out = {"kept": 0, "removed": 0, "refused": []}
    for eid in ids:
        r = con.execute("SELECT name, ev_id FROM new_records WHERE entity_id=? AND status='proposed'", (eid,)).fetchone()
        if r is None:
            continue
        if decision == "keep":
            con.execute("UPDATE new_records SET status='kept', decided=?, actor=? WHERE entity_id=?", (store.today(), actor, eid))
            out["kept"] += 1
            try:                                                       # held while proposed: a close name now gets its identity check
                from . import aiqueue
                aiqueue.confirm_identity(con, eid, r[1])
            except Exception:
                pass
            continue
        con.execute("SAVEPOINT nr")
        try:
            _remove_one(con, eid)
        except (ValueError, LookupError, sqlite3.Error) as e:           # one record that cannot go never stops the rest
            con.execute("ROLLBACK TO nr"); con.execute("RELEASE nr")
            out["refused"].append({"name": r[0], "why": str(e)})
            continue
        con.execute("RELEASE nr")
        con.execute("UPDATE new_records SET status='removed', decided=?, actor=? WHERE entity_id=?", (store.today(), actor, eid))
        out["removed"] += 1
    refresh_task(con)
    return out

def refresh_task(con):
    """One Triage task for everything waiting: opened (or reopened) with the count, closed when nothing waits."""
    _ensure(con)
    n = con.execute("SELECT COUNT(*) FROM new_records WHERE status='proposed'").fetchone()[0]
    row = con.execute("SELECT id, status FROM actions WHERE ref=?", (REF,)).fetchone()
    title = f"Review {n} new record{'s' if n != 1 else ''} added automatically"
    nxt = ("Sources added these people and organizations on their own. Keep the ones that belong in the case and remove the rest; until then they are not checked "
           "against the IRS lists or looked for in new documents.")
    if row is None:
        if not n:
            return None
        aid = store.new_id()
        con.execute("INSERT INTO actions(id,ref,kind,title,sent_date,status,status_text,status_basis,next_step,updated,loaded_from,ai_class,ai_class_basis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, REF, "follow_up", title, store.today(), "new", "New records to review", "manual", nxt, store.today(), "new-records", "human", "manual"))
        return aid
    aid, status = row
    if n:
        con.execute("UPDATE actions SET title=?, next_step=?, status=CASE WHEN status='complete' THEN 'new' ELSE status END, updated=? WHERE id=?", (title, nxt, store.today(), aid))
    elif status != "complete":
        con.execute("UPDATE actions SET title=?, status='complete', status_text='Nothing waiting', updated=? WHERE id=?", ("Review new records added automatically (none waiting)", store.today(), aid))
    return aid

def summary(con):
    """{"waiting": n, "action_id": id or ""} for a page header."""
    _ensure(con)
    n = con.execute("SELECT COUNT(*) FROM new_records WHERE status='proposed'").fetchone()[0]
    r = con.execute("SELECT id FROM actions WHERE ref=?", (REF,)).fetchone()
    return {"waiting": n, "action_id": r[0] if r else ""}
