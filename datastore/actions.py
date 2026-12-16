"""Action tracker helpers: import a Markdown tracker into the actions table, and confirm statuses. Standard library only.

A tracker is a Markdown file with one or more tables. Columns are matched by header name (case-insensitive):
  ref      '#', 'ref', 'no'                  required
  title    'subject', 'scope', 'request', 'title', 'item'   required
  to       'to', 'agency', 'recipient'
  sent     'sent', 'date'
  status   'status'
  thread   'thread', 'link', 'gmail thread'
A table under a heading containing 'draft' is imported as kind=draft, status=new; under 'follow' as follow_up; otherwise
records_request. Statuses are guessed from the wording (new | pending | complete) and marked status_basis='heuristic' until a
person calls set_status(), which marks them 'manual'. Re-imports never overwrite a manual status.
"""
import re
from pathlib import Path
from . import lifecycle, store

ALIASES = {"ref": ("#", "ref", "no", "no.", "draft"), "title": ("subject / scope", "subject", "scope", "request", "title", "item"),
           "to": ("to", "agency", "recipient"), "sent": ("sent", "date"), "status": ("status",), "thread": ("thread", "link", "gmail thread")}
COMPLETE = re.compile(r"\b(complete|completed|fulfilled|closed|full release|answered|denied|released in full)\b|^\W*received\b", re.I)
NEW = re.compile(r"\b(draft|drafted|not sent|not drafted|held|needed|open)\b", re.I)

def status_from_text(text, default="pending"):
    head = (text or "")[:120]
    if COMPLETE.search(head):
        return "complete"
    if NEW.search(head):
        return "new"
    return default

def clean(s):
    return re.sub(r"\*\*|`", "", s or "").strip()

def iso(s):
    m = re.search(r"\d{4}-\d{2}-\d{2}", s or "")
    return m.group(0) if m else None

def _cols(header):
    names = [clean(h).lower() for h in header]
    out = {}
    for key, options in ALIASES.items():
        for i, n in enumerate(names):
            if n in options and key not in out:
                out[key] = i
    return out

def _kind(heading):
    h = heading.lower()
    return ("draft", "new") if "draft" in h else (("follow_up", None) if "follow" in h else ("records_request", None))

def import_tracker(con, md_path, loaded_from=None):
    loaded_from = loaded_from or Path(md_path).name
    heading, header, cols, n = "", None, {}, 0
    for line in Path(md_path).read_text().split("\n"):
        if line.startswith("#"):
            heading, header = line.lstrip("# ").strip(), None
            continue
        if not line.startswith("|"):
            header = None if line.strip() == "" else header
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
            continue
        if header is None:
            header, cols = cells, _cols(cells)
            if "ref" not in cols or "title" not in cols:
                header = None
            continue
        get = lambda k: clean(cells[cols[k]]) if k in cols and cols[k] < len(cells) else ""
        ref, title = get("ref"), get("title")
        if not ref or not title:
            continue
        kind, forced = _kind(heading)
        status_text = get("status") or ("Drafted, not sent" if kind == "draft" else "")
        status = forced or status_from_text(status_text)
        to = get("to")
        to_id = store.named(con, "Business", re.split(r"\s*[(;]", to)[0][:120], "Recipient named in the tracker") if to else None
        con.execute("""INSERT INTO actions(id,ref,kind,title,to_entity_id,sent_date,status,status_text,status_basis,thread_ref,updated,loaded_from)
                       VALUES (?,?,?,?,?,?,?,?,'heuristic',?,?,?)
                       ON CONFLICT(loaded_from,ref) DO UPDATE SET kind=excluded.kind,title=excluded.title,to_entity_id=excluded.to_entity_id,
                       sent_date=excluded.sent_date,thread_ref=excluded.thread_ref,status_text=excluded.status_text,
                       status=CASE WHEN status_basis='manual' THEN status ELSE excluded.status END,
                       updated=CASE WHEN title!=excluded.title OR status_text!=excluded.status_text THEN excluded.updated ELSE updated END""",
                    (store.new_id(), ref, kind, title, to_id, iso(get("sent")), status, status_text, get("thread"), store.today(), loaded_from))
        n += 1
    con.commit()
    return n

def set_status(con, ref, status, loaded_from=None):
    """A person confirms a status. Marks it manual so re-imports keep it."""
    if status not in ("new", "pending", "complete", "on_hold", "with_agency"):
        raise ValueError("status must be new, pending, complete, on_hold or with_agency")
    q = "UPDATE actions SET status=?, status_basis='manual', updated=? WHERE ref=?" + (" AND loaded_from=?" if loaded_from else "")
    cur = con.execute(q, (status, store.today(), ref) + ((loaded_from,) if loaded_from else ()))
    con.commit()
    return cur.rowcount

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Import a Markdown tracker into the actions table")
    ap.add_argument("tracker"); ap.add_argument("--db", required=True)
    a = ap.parse_args()
    c = store.connect(a.db)
    print(import_tracker(c, a.tracker), "rows imported")
    c.close()


def add_event(con, action_id, date, kind, summary="", source_evidence="", message_ref=""):
    """Record one event on an action and apply its effects (last contact, status on submit or close, statutory due date on extension).
    Returns the new event id, or None when the action does not exist. The caller commits."""
    a = con.execute("SELECT status, jurisdiction, sent_date FROM actions WHERE id=?", (action_id,)).fetchone()
    if a is None:
        return None
    eid = store.new_id()
    con.execute("INSERT INTO action_events(id,action_id,event_date,kind,summary,source_evidence,message_ref,created) VALUES (?,?,?,?,?,?,?,?)",
                (eid, action_id, date[:10], kind, str(summary)[:2000], str(source_evidence)[:200], str(message_ref)[:200], store.today()))
    sets, args = ["last_contact=MAX(COALESCE(last_contact,''), ?)", "updated=?"], [date[:10], store.today()]
    if kind == "submitted" and a[0] == "new":
        sets.append("status='pending', status_basis='manual'")
    if kind == "closed":
        sets += ["status='complete'", "status_basis='manual'", "closed_date=?"]; args.append(date[:10])
    if kind == "extension" and a[1] in lifecycle.RULES and lifecycle.suggest_due(a[1], a[2], True):
        sets += ["due_date=?", "due_basis='statutory'"]; args.append(lifecycle.suggest_due(a[1], a[2], True))
    con.execute(f"UPDATE actions SET {', '.join(sets)} WHERE id=?", args + [action_id])
    return eid
