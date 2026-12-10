"""Boards: a governing body (a school board, a county commission) as an entity, tied to the parent body it belongs to.

A board is a Business entity carrying the fact entity_kind=board; its parent (the district, the county) is another entity linked by a
part_of fact. Votes, events and notes (board_notes) point at the board with board_id, so one case can hold several boards and several
sources for each. Standard library only.
"""
import re
from . import store

def create(con, name, parent_name="", parent_id=None):
    """Make (or find) a board entity and optionally tie it to a parent. Returns (board_id, created). The caller commits."""
    name = store.norm(name)
    if not name or len(name) > 200:
        raise ValueError("a board name is required")
    existing = con.execute("SELECT id FROM entities WHERE type='Business' AND name=?", (name,)).fetchone()
    bid = existing[0] if existing else store.named(con, "Business", name)
    if con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='entity_kind' AND value='board'", (bid,)).fetchone() is None:
        store.add_fact(con, bid, "entity_kind", "board", loaded_from="boards", match_basis="manual")
    pid = parent_id
    if parent_id:
        if con.execute("SELECT 1 FROM entities WHERE id=?", (parent_id,)).fetchone() is None:
            raise LookupError("no such parent entity")
    elif parent_name.strip():
        pid = store.named(con, "Business", parent_name.strip())
    if pid:
        if pid == bid:
            raise ValueError("a board cannot be its own parent")
        pname = con.execute("SELECT name FROM entities WHERE id=?", (pid,)).fetchone()[0]
        if con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='part_of' AND related_entity_id=?", (bid, pid)).fetchone() is None:
            store.add_fact(con, bid, "part_of", pname, related=pid, loaded_from="boards", match_basis="id")
    return bid, existing is None

def resolve(con, name):
    """The board id for a name, creating the board when it is new (a connector names the board its votes belong to)."""
    return create(con, name)[0]

def listing(con):
    """Every board with its parent and what it holds."""
    rows = []
    for bid, name in con.execute("""SELECT e.id, e.name FROM entities e JOIN facts f ON f.entity_id=e.id AND f.field='entity_kind' AND f.value='board' GROUP BY e.id ORDER BY e.name"""):
        parent = con.execute("SELECT r.id, r.name FROM facts f JOIN entities r ON r.id=f.related_entity_id WHERE f.entity_id=? AND f.field='part_of' LIMIT 1", (bid,)).fetchone()
        v = con.execute("SELECT COUNT(*), SUM(ballots_json!=''), MIN(meeting_date), MAX(meeting_date) FROM board_notes WHERE board_id=? AND kind='vote'", (bid,)).fetchone()
        rows.append({"id": bid, "name": name, "parent": {"id": parent[0], "name": parent[1]} if parent else None,
                     "votes": v[0], "roll_calls": v[1] or 0, "first": v[2], "last": v[3],
                     "events": con.execute("SELECT COUNT(*) FROM board_notes WHERE board_id=? AND kind='event'", (bid,)).fetchone()[0]})
    return rows

def claim(con, board_id, loaded_from=None):
    """Assign board notes that belong to no board yet (optionally only those from one source) to this board. Returns how many."""
    q, a = "UPDATE board_notes SET board_id=? WHERE board_id IS NULL", [board_id]
    if loaded_from:
        q += " AND loaded_from=?"; a.append(loaded_from)
    return con.execute(q, a).rowcount

def add_band(con, board_id, label, start, end, role=""):
    for d in (start, end):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d or ""):
            raise ValueError("dates look like 2024-01-09")
    if end < start:
        raise ValueError("the end is before the start")
    if not label.strip():
        raise ValueError("a label is required")
    bid = store.new_id()
    con.execute("INSERT INTO board_bands(id,board_id,label,role,start,end) VALUES (?,?,?,?,?,?)", (bid, board_id, label.strip()[:40], role[:40], start, end))
    return bid
