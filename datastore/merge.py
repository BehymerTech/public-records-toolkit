"""Join several Person entities into one, safely and undoably. Standard library only.

A merge repoints everything that referenced the lost people (facts, relationships, actions, board notes) to the kept
person, records each lost name as an alias, and writes a row per lost person to the `merges` table holding what is needed
to undo it. It refuses when the people are provably different: two different official IDs, or two different birth
dates or birth years (birth data is a deconfliction fact).
"""
import datetime, json, sqlite3

from . import store

class MergeError(Exception):
    pass

def _vals(con, eid, field):
    return {r[0] for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field=? AND value!=''", (eid, field))}

def check(con, ids):
    """Return {"people": [...], "conflicts": [...], "warnings": [...]} for a proposed join. Nothing is changed."""
    ids = list(dict.fromkeys(ids))
    rows = [con.execute("SELECT id,type,name,raw_name,description,source_evidence,updated FROM entities WHERE id=?", (i,)).fetchone() for i in ids]
    out = {"people": [], "conflicts": [], "warnings": []}
    if any(r is None for r in rows):
        raise MergeError("unknown entity")
    if len(ids) < 2:
        raise MergeError("choose at least two people")
    if any(r[1] != "Person" for r in rows):
        raise MergeError("only people can be joined")
    for r in rows:
        eid = r[0]
        out["people"].append({
            "id": eid, "name": r[2], "raw_name": r[3], "updated": r[6],
            "state_ids": sorted(_vals(con, eid, "state_id")), "birth_dates": sorted(_vals(con, eid, "birth_date")),
            "birth_years": sorted(_vals(con, eid, "birth_year")),
            "bucket": bool(con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='bucket'", (eid,)).fetchone()),
            "facts": con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (eid,)).fetchone()[0],
            "actions": con.execute("SELECT COUNT(*) FROM actions WHERE subject_entity_id=? OR to_entity_id=?", (eid, eid)).fetchone()[0],
            "board_notes": con.execute("SELECT COUNT(*) FROM board_notes WHERE entity_id=?", (eid,)).fetchone()[0],
        })
    for label, key in (("official ID", "state_ids"), ("birth date", "birth_dates"), ("birth year", "birth_years")):
        pool = [set(p[key]) for p in out["people"] if p[key]]
        if len(pool) > 1 and not set.intersection(*pool):
            out["conflicts"].append(f"They have different {label}s: " + "; ".join(f"{p['name']}: {', '.join(p[key])}" for p in out["people"] if p[key]))
    # a birth year is compatible with a full date from the same year
    ys = {d[:4] for p in out["people"] for d in p["birth_dates"]}
    yrs = {y for p in out["people"] for y in p["birth_years"]}
    if ys and yrs and not (ys & yrs) and not any("birth" in c for c in out["conflicts"]):
        out["conflicts"].append("A birth year on one person does not match the birth date on another.")
    if sum(1 for p in out["people"] if p["bucket"]) :
        out["warnings"].append("One of these is an ambiguous-name bucket (facts that could not be assigned to a person); joining it assigns all of them to the kept person.")
    if not any(p["state_ids"] for p in out["people"]):
        out["warnings"].append("None has an official ID, so nothing confirms they are the same person.")
    if not any(p["birth_dates"] or p["birth_years"] for p in out["people"]):
        out["warnings"].append("No birth date or year is recorded to confirm they are the same person.")
    return out

def merge(con, keep_id, lose_ids, how="ui"):
    """Join lose_ids into keep_id. Returns {"merged": n, "facts_moved": n, "merge_ids": [...]}. All or nothing."""
    lose_ids = [i for i in dict.fromkeys(lose_ids) if i != keep_id]
    chk = check(con, [keep_id] + lose_ids)
    if chk["conflicts"]:
        raise MergeError(" ".join(chk["conflicts"]))
    now = datetime.datetime.now().isoformat(timespec="seconds")
    keep = con.execute("SELECT name, description, source_evidence FROM entities WHERE id=?", (keep_id,)).fetchone()
    desc, ev = keep[1], keep[2]
    moved_total, merge_ids = 0, []
    try:
        con.execute("SAVEPOINT merge")
        for lid in lose_ids:
            lost = dict(zip(("id", "type", "name", "raw_name", "name_key", "description", "source_evidence", "updated"),
                            con.execute("SELECT id,type,name,raw_name,name_key,description,source_evidence,updated FROM entities WHERE id=?", (lid,)).fetchone()))
            snap = {"entity": lost, "facts": [], "related": [], "actions_subject": [], "actions_to": [], "board_notes": [], "dropped": []}
            cols = [r[1] for r in con.execute("PRAGMA table_info(facts)")]
            for row in con.execute("SELECT * FROM facts WHERE entity_id=?", (lid,)).fetchall():
                try:
                    con.execute("SAVEPOINT mv"); con.execute("UPDATE facts SET entity_id=? WHERE id=?", (keep_id, row[0])); con.execute("RELEASE mv")
                    snap["facts"].append(row[0])
                except sqlite3.IntegrityError:                    # the kept person already has this exact fact
                    con.execute("ROLLBACK TO mv"); con.execute("RELEASE mv")
                    con.execute("DELETE FROM facts WHERE id=?", (row[0],))
                    snap["dropped"].append(dict(zip(cols, row)))
            snap["related"] = [r[0] for r in con.execute("SELECT id FROM facts WHERE related_entity_id=?", (lid,))]
            con.execute("UPDATE facts SET related_entity_id=? WHERE related_entity_id=?", (keep_id, lid))
            snap["actions_subject"] = [r[0] for r in con.execute("SELECT id FROM actions WHERE subject_entity_id=?", (lid,))]
            snap["actions_to"] = [r[0] for r in con.execute("SELECT id FROM actions WHERE to_entity_id=?", (lid,))]
            snap["board_notes"] = [r[0] for r in con.execute("SELECT id FROM board_notes WHERE entity_id=?", (lid,))]
            con.execute("UPDATE actions SET subject_entity_id=? WHERE subject_entity_id=?", (keep_id, lid))
            con.execute("UPDATE actions SET to_entity_id=? WHERE to_entity_id=?", (keep_id, lid))
            con.execute("UPDATE board_notes SET entity_id=? WHERE entity_id=?", (keep_id, lid))
            mid = store.new_id()
            for nm in {lost["name"], lost["raw_name"]} - {keep[0], ""}:
                store.add_fact(con, keep_id, "alias", nm, note="joined from a duplicate", record_ref=mid, match_basis="merged", loaded_from="merge")
            desc = desc or lost["description"]
            ev = store._merge_ev(ev, lost["source_evidence"])
            con.execute("DELETE FROM entities WHERE id=?", (lid,))
            con.execute("INSERT INTO merges(id,merged_at,kept_id,lost_id,lost_name,how,snapshot) VALUES (?,?,?,?,?,?,?)",
                        (mid, now, keep_id, lid, lost["name"], how, json.dumps(snap)))
            moved_total += len(snap["facts"]); merge_ids.append(mid)
        con.execute("UPDATE entities SET description=?, source_evidence=?, updated=? WHERE id=?", (desc, ev, store.today(), keep_id))
        con.execute("RELEASE merge")
    except Exception:
        con.execute("ROLLBACK TO merge"); con.execute("RELEASE merge")
        raise
    con.commit()
    return {"merged": len(lose_ids), "facts_moved": moved_total, "merge_ids": merge_ids}

def undo(con, merge_id):
    """Reverse one merge: recreate the lost person and give back what was moved. Aliases added by the merge are removed."""
    r = con.execute("SELECT kept_id, snapshot, undone_at FROM merges WHERE id=?", (merge_id,)).fetchone()
    if r is None:
        raise MergeError("no such merge")
    if r[2]:
        raise MergeError("already undone")
    kept, snap = r[0], json.loads(r[1])
    e = snap["entity"]
    if con.execute("SELECT 1 FROM entities WHERE id=?", (kept,)).fetchone() is None:
        raise MergeError("the kept person no longer exists (it was merged again); undo that merge first")
    con.execute("INSERT INTO entities(id,type,name,raw_name,name_key,description,source_evidence,updated) VALUES (?,?,?,?,?,?,?,?)",
                (e["id"], e["type"], e["name"], e["raw_name"], e["name_key"], e["description"], e["source_evidence"], e["updated"]))
    for fid in snap["facts"]:
        con.execute("UPDATE facts SET entity_id=? WHERE id=?", (e["id"], fid))
    for fid in snap["related"]:
        con.execute("UPDATE facts SET related_entity_id=? WHERE id=?", (e["id"], fid))
    for aid in snap["actions_subject"]:
        con.execute("UPDATE actions SET subject_entity_id=? WHERE id=?", (e["id"], aid))
    for aid in snap["actions_to"]:
        con.execute("UPDATE actions SET to_entity_id=? WHERE id=?", (e["id"], aid))
    for nid in snap["board_notes"]:
        con.execute("UPDATE board_notes SET entity_id=? WHERE id=?", (e["id"], nid))
    for d in snap["dropped"]:
        cols = list(d)
        con.execute(f"INSERT OR IGNORE INTO facts({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [d[c] for c in cols])
    con.execute("DELETE FROM facts WHERE record_ref=? AND loaded_from='merge' AND entity_id=?", (merge_id, kept))
    con.execute("UPDATE merges SET undone_at=? WHERE id=?", (datetime.datetime.now().isoformat(timespec="seconds"), merge_id))
    con.commit()
    return {"restored": e["name"], "id": e["id"]}

def duplicate_groups(con):
    """Groups of people that share a name key, as lists of ids (largest groups first). Not necessarily the same person."""
    rows = con.execute("""SELECT name_key, GROUP_CONCAT(id) FROM entities WHERE type='Person' AND name_key!=''
                          GROUP BY name_key HAVING COUNT(*)>1 ORDER BY COUNT(*) DESC, name_key""").fetchall()
    return [(k, ids.split(",")) for k, ids in rows]
