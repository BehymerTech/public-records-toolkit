"""Join several Person entities into one, safely and undoably. Standard library only.

A merge repoints everything that referenced the lost people (facts, relationships, actions, board notes) to the kept
person, records each lost name that is not an exact match as an alias (entity_aliases), and writes a row per lost person to the `merges` table holding what is needed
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
    if len({r[1] for r in rows}) != 1 or rows[0][1] not in ("Person", "Address", "Business"):
        raise MergeError("only people, businesses or addresses can be joined, and only with the same kind")
    typ = rows[0][1]
    for r in con.execute(f"SELECT a, b, reason FROM not_duplicates WHERE a IN ({','.join('?' * len(ids))}) AND b IN ({','.join('?' * len(ids))})", ids + ids):
        out["conflicts"].append(f"These were recorded as different: {r[2] or 'no reason given'}")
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
            "comments": con.execute("SELECT COUNT(*) FROM comments WHERE target_type='entity' AND target_id=?", (eid,)).fetchone()[0],
            "aliases": [r[0] for r in con.execute("SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY alias", (eid,))],
        })
    if typ == "Business":                                  # two businesses with different official numbers are different businesses
        for label, field in (("entity number", "entity_no"), ("EIN", "ein")):
            pool = [_vals(con, p["id"], field) for p in out["people"]]
            pool = [x for x in pool if x]
            if len(pool) > 1 and not set.intersection(*pool):
                out["conflicts"].append(f"They have different {label}s: " + "; ".join(f"{p['name']}: {', '.join(sorted(_vals(con, p['id'], field)))}" for p in out["people"] if _vals(con, p["id"], field)))
        if not any(_vals(con, p["id"], f) for p in out["people"] for f in ("entity_no", "ein")):
            out["warnings"].append("None has an entity number or EIN, so nothing confirms they are the same business.")
        return out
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

KEYED = (("entity_groups", ("entity_id", "grp")), ("entity_tags", ("entity_id", "tag_id")))      # rows whose key includes the entity

def _carry_over(con, snap, keep_id, lid):
    """Groups, tags, photos and board bands that belong to the lost entity move to the kept one (a row the kept one already has is not duplicated)."""
    for table, key in KEYED:
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
        rows = [dict(zip(cols, r)) for r in con.execute(f"SELECT * FROM {table} WHERE entity_id=?", (lid,))]
        added = []
        for d in rows:
            con.execute(f"DELETE FROM {table} WHERE entity_id=? AND {key[1]}=?", (lid, d[key[1]]))
            new = {**d, "entity_id": keep_id}
            if con.execute(f"INSERT OR IGNORE INTO {table}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [new[c] for c in cols]).rowcount:
                added.append(d[key[1]])
        snap[table] = {"rows": rows, "added": added}
    cols = [r[1] for r in con.execute("PRAGMA table_info(entity_photos)")]
    moved, dropped = [], []
    for row in con.execute("SELECT * FROM entity_photos WHERE entity_id=?", (lid,)).fetchall():
        if con.execute("SELECT 1 FROM entity_photos WHERE entity_id=? AND sha256=?", (keep_id, row[cols.index("sha256")])).fetchone():
            dropped.append(dict(zip(cols, row))); con.execute("DELETE FROM entity_photos WHERE id=?", (row[0],))
        else:
            con.execute("UPDATE entity_photos SET entity_id=?, is_primary=0 WHERE id=?", (keep_id, row[0])); moved.append(row[0])
    snap["photos"] = {"moved": moved, "dropped": dropped}
    snap["bands"] = [r[0] for r in con.execute("SELECT id FROM board_bands WHERE board_id=?", (lid,))]
    con.execute("UPDATE board_bands SET board_id=? WHERE board_id=?", (keep_id, lid))

def _give_back(con, snap, keep_id, lid):
    for table, key in KEYED:
        part = snap.get(table) or {"rows": [], "added": []}
        for k in part["added"]:
            con.execute(f"DELETE FROM {table} WHERE entity_id=? AND {key[1]}=?", (keep_id, k))
        for d in part["rows"]:
            con.execute(f"INSERT OR IGNORE INTO {table}({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    ph = snap.get("photos") or {"moved": [], "dropped": []}
    for pid in ph["moved"]:
        con.execute("UPDATE entity_photos SET entity_id=? WHERE id=?", (lid, pid))
    for d in ph["dropped"]:
        con.execute(f"INSERT OR IGNORE INTO entity_photos({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    for bid in snap.get("bands", []):
        con.execute("UPDATE board_bands SET board_id=? WHERE id=?", (lid, bid))

def recheck_duplicates(con):
    """Re-run the duplicate check so the `duplicate` tag leaves entities that no longer have a possible twin (after a merge or an undo). Never blocks the merge."""
    try:
        from . import duplicates
        con.execute("SAVEPOINT dupcheck"); duplicates.refresh(con); con.execute("RELEASE dupcheck")
    except Exception:
        con.execute("ROLLBACK TO dupcheck"); con.execute("RELEASE dupcheck")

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
            snap = {"entity": lost, "facts": [], "related": [], "actions_subject": [], "actions_to": [], "board_notes": [], "dropped": [],
                    "findings": [], "claims": [], "links_a": [], "links_b": [], "comments": [], "aliases": []}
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
            for key, sql in (("findings", "SELECT id FROM findings WHERE entity_id=?"), ("claims", "SELECT id FROM claims WHERE subject_entity_id=?"),
                             ("links_a", "SELECT id FROM links WHERE a_entity_id=?"), ("links_b", "SELECT id FROM links WHERE b_entity_id=?"),
                             ("comments", "SELECT id FROM comments WHERE target_type='entity' AND target_id=?"),
                             ("aliases", "SELECT id FROM entity_aliases WHERE entity_id=?")):
                snap[key] = [r[0] for r in con.execute(sql, (lid,))]
            # a link between the two people being joined would point at one person on both ends: set it aside (undo restores it)
            lcols = [r[1] for r in con.execute("PRAGMA table_info(links)")]
            snap["dropped_links"] = [dict(zip(lcols, r)) for r in con.execute("SELECT * FROM links WHERE (a_entity_id=? AND b_entity_id=?) OR (a_entity_id=? AND b_entity_id=?)", (keep_id, lid, lid, keep_id))]
            for d in snap["dropped_links"]:
                con.execute("DELETE FROM links WHERE id=?", (d["id"],))
            # a link the kept record already has (same other end, same label) is not carried over twice: the lost record's copy is set aside, and undo restores it
            have = {d["id"] for d in snap["dropped_links"]}
            for mine, other in (("a_entity_id", "b_entity_id"), ("b_entity_id", "a_entity_id")):
                for r in con.execute(f"SELECT l.* FROM links l WHERE l.{mine}=? AND EXISTS (SELECT 1 FROM links k WHERE k.{mine}=? AND k.{other}=l.{other} AND k.kind=l.kind AND k.id!=l.id)", (lid, keep_id)).fetchall():
                    d = dict(zip(lcols, r))
                    if d["id"] not in have:
                        snap["dropped_links"].append(d); have.add(d["id"]); con.execute("DELETE FROM links WHERE id=?", (d["id"],))
            snap["links_a"] = [i for i in snap["links_a"] if i not in {d["id"] for d in snap["dropped_links"]}]
            snap["links_b"] = [i for i in snap["links_b"] if i not in {d["id"] for d in snap["dropped_links"]}]
            con.execute("UPDATE findings SET entity_id=? WHERE entity_id=?", (keep_id, lid))
            con.execute("UPDATE claims SET subject_entity_id=? WHERE subject_entity_id=?", (keep_id, lid))
            con.execute("UPDATE links SET a_entity_id=? WHERE a_entity_id=?", (keep_id, lid))
            con.execute("UPDATE links SET b_entity_id=? WHERE b_entity_id=?", (keep_id, lid))
            con.execute("UPDATE comments SET target_id=? WHERE target_type='entity' AND target_id=?", (keep_id, lid))
            for aid in list(snap["aliases"]):                     # (a copy: a duplicate is removed from the list as it is dropped) the lost person's own aliases follow; a duplicate of one the kept person has is dropped
                try:
                    con.execute("SAVEPOINT al")
                    if (con.execute("SELECT lower(alias) FROM entity_aliases WHERE id=?", (aid,)).fetchone() or [""])[0] == keep[0].lower():
                        raise sqlite3.IntegrityError("the kept record's own name is not its alias")
                    con.execute("UPDATE entity_aliases SET entity_id=? WHERE id=?", (keep_id, aid)); con.execute("RELEASE al")
                except sqlite3.IntegrityError:
                    con.execute("ROLLBACK TO al"); con.execute("RELEASE al")
                    snap["dropped_aliases"] = snap.get("dropped_aliases", []) + [dict(zip(("id", "alias", "alias_key", "source", "source_ref", "note", "created"), con.execute("SELECT id,alias,alias_key,source,source_ref,note,created FROM entity_aliases WHERE id=?", (aid,)).fetchone()))]
                    con.execute("DELETE FROM entity_aliases WHERE id=?", (aid,))
                    snap["aliases"].remove(aid)
            _carry_over(con, snap, keep_id, lid)
            mid = store.new_id()
            for nm in sorted({lost["name"], lost["raw_name"]} - {keep[0], ""}):          # names that are not exact matches become aliases
                store.add_alias(con, keep_id, nm, "merge", mid, "joined from a duplicate")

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
    recheck_duplicates(con)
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
    _give_back(con, snap, kept, e["id"])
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
    for key, sql in (("findings", "UPDATE findings SET entity_id=? WHERE id=?"), ("claims", "UPDATE claims SET subject_entity_id=? WHERE id=?"),
                     ("links_a", "UPDATE links SET a_entity_id=? WHERE id=?"), ("links_b", "UPDATE links SET b_entity_id=? WHERE id=?"),
                     ("comments", "UPDATE comments SET target_id=? WHERE id=?"), ("aliases", "UPDATE entity_aliases SET entity_id=? WHERE id=?")):
        for rid in snap.get(key, []):
            con.execute(sql, (e["id"], rid))
    for d in snap.get("dropped_links", []):
        con.execute(f"INSERT OR IGNORE INTO links({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    for d in snap.get("dropped_aliases", []):
        con.execute("INSERT OR IGNORE INTO entity_aliases(id,entity_id,alias,alias_key,source,source_ref,note,created) VALUES (?,?,?,?,?,?,?,?)",
                    (d["id"], e["id"], d["alias"], d["alias_key"], d["source"], d["source_ref"], d["note"], d["created"]))
    con.execute("DELETE FROM entity_aliases WHERE source='merge' AND source_ref=? AND entity_id=?", (merge_id, kept))
    con.execute("UPDATE merges SET undone_at=? WHERE id=?", (datetime.datetime.now().isoformat(timespec="seconds"), merge_id))
    recheck_duplicates(con)
    con.commit()
    return {"restored": e["name"], "id": e["id"]}

def duplicate_groups(con):
    """Groups of people that share a name key, as lists of ids (largest groups first). Not necessarily the same person."""
    rows = con.execute("""SELECT name_key, GROUP_CONCAT(id) FROM entities WHERE type='Person' AND name_key!=''
                          GROUP BY name_key HAVING COUNT(*)>1 ORDER BY COUNT(*) DESC, name_key""").fetchall()
    return [(k, ids.split(",")) for k, ids in rows]
