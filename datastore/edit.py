"""Hand edits to entities and facts, for cleaning up data. Standard library only.

Every change is written to entity_edits (what, when, before and after). A fact that was corrected or deleted leaves a tombstone so
loading the same source again does not bring the original back. Names follow the same rules as loading: a person's name is normalized
and gets a match key; a business or address name must stay unique (to merge two, use Join). Callers commit.
"""
import datetime, json
from . import social, store
from .names import normalize_name

TYPES = ("Person", "Business", "Address")          # Social accounts are edited by platform and handle, and cannot be retyped here
MAX_NAME, MAX_TEXT = 200, 4000

def log(con, entity_id, action, **detail):
    con.execute("INSERT INTO entity_edits(id,entity_id,at,action,detail) VALUES (?,?,?,?,?)",
                (store.new_id(), entity_id, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), action, json.dumps(detail, ensure_ascii=False)))

def _entity(con, eid):
    r = con.execute("SELECT id, type, name, raw_name, description FROM entities WHERE id=?", (eid,)).fetchone()
    if r is None:
        raise LookupError("no such entity")
    return dict(zip(("id", "type", "name", "raw_name", "description"), r))

def edit_entity(con, eid, name=None, description=None, type_=None, keep_alias=True):
    """Change an entity's name, description or type. Returns what changed."""
    e = _entity(con, eid)
    changed = {}
    new_type = type_ or e["type"]
    if type_ is not None and type_ != e["type"]:
        if e["type"] == "Social" or type_ not in TYPES:
            raise ValueError("an account's type is fixed; a person, business or address can be changed among those three")
        changed["type"] = [e["type"], type_]
    if name is not None:
        raw = store.norm(name)
        if not raw or len(raw) > MAX_NAME:
            raise ValueError(f"a name is required (up to {MAX_NAME} characters)")
        if e["type"] == "Social":
            raise ValueError("change an account's platform or handle instead; its name follows from them")
        display, key = normalize_name(raw) if new_type == "Person" else (raw, "")
        display = display or raw
        if new_type != "Person" and con.execute("SELECT 1 FROM entities WHERE type=? AND name=? AND id!=?", (new_type, display, eid)).fetchone():
            raise ValueError(f"another {new_type.lower()} is already named that; use Join to combine them")
        if display != e["name"]:
            changed["name"] = [e["name"], display]
    elif "type" in changed:                                           # retyping keeps the name but may change how it is keyed
        display, key = (normalize_name(e["name"]) if new_type == "Person" else (e["name"], ""))
        display = display or e["name"]
        if new_type != "Person" and con.execute("SELECT 1 FROM entities WHERE type=? AND name=? AND id!=?", (new_type, display, eid)).fetchone():
            raise ValueError(f"another {new_type.lower()} is already named that; use Join to combine them")
    if description is not None and description.strip() != e["description"]:
        if len(description) > MAX_TEXT:
            raise ValueError(f"the description is too long (up to {MAX_TEXT} characters)")
        changed["description"] = [e["description"], description.strip()]
    if not changed:
        return {}
    if "name" in changed or "type" in changed:
        con.execute("UPDATE entities SET type=?, name=?, name_key=?, raw_name=? WHERE id=?", (new_type, display, key, raw if name is not None else e["raw_name"], eid))
        if "name" in changed and keep_alias and e["type"] == "Person":
            store.add_alias(con, eid, e["name"], "edit", "", "name before it was edited")
    if "description" in changed:
        con.execute("UPDATE entities SET description=? WHERE id=?", (changed["description"][1], eid))
    con.execute("UPDATE entities SET updated=? WHERE id=?", (store.today(), eid))
    for k, (old, new) in changed.items():
        log(con, eid, {"name": "rename", "description": "describe", "type": "retype"}[k], before=old, after=new)
    return changed

def add_alias(con, eid, alias, note=""):
    """Another name for a person or business, added by hand (an abbreviation, a former name, how documents write it). Logged. Raises ValueError for an empty or
    over-long alias, one equal to the record's own name, or one already recorded."""
    e = _entity(con, eid)
    if e["type"] not in ("Person", "Business"):
        raise ValueError("only a person or a business has other names")
    alias = store.norm(alias)
    if not alias or len(alias) > MAX_NAME:
        raise ValueError(f"an alias is required (up to {MAX_NAME} characters)")
    if con.execute("SELECT 1 FROM entity_aliases WHERE entity_id=? AND lower(alias)=lower(?)", (eid, alias)).fetchone() or alias.lower() == e["name"].lower() \
            or not store.add_alias(con, eid, alias, "manual", "", store.norm(note)[:500]):
        raise ValueError("that is already this record's name or one of its aliases")
    con.execute("UPDATE entities SET updated=? WHERE id=?", (store.today(), eid))
    log(con, eid, "alias-add", value=alias)
    return alias

def remove_alias(con, eid, alias_id):
    r = con.execute("SELECT alias FROM entity_aliases WHERE id=? AND entity_id=?", (alias_id, eid)).fetchone()
    if r is None:
        raise LookupError("no such alias")
    con.execute("DELETE FROM entity_aliases WHERE id=?", (alias_id,))
    log(con, eid, "alias-remove", value=r[0])

def _fact(con, fid):
    cur = con.execute("SELECT id, entity_id, field, value, note, date, date_end, related_entity_id, record_ref, loaded_from FROM facts WHERE id=?", (fid,))
    r = cur.fetchone()
    if r is None:
        raise LookupError("no such fact")
    return dict(zip([c[0] for c in cur.description], r))

def _tombstone(con, f):
    con.execute("INSERT OR IGNORE INTO fact_tombstones(entity_id,field,value,date,related,record_ref,loaded_from,note,created) VALUES (?,?,?,?,?,?,?,?,?)",
                (f["entity_id"], f["field"], f["value"], f["date"] or "", f["related_entity_id"] or "", f["record_ref"], f["loaded_from"], f["note"], store.today()))

def _guard_social(con, f):
    t = con.execute("SELECT type FROM entities WHERE id=?", (f["entity_id"],)).fetchone()[0]
    if t == "Social" and f["field"] in ("platform", "handle"):
        raise ValueError("change an account's platform or handle with Edit account, so its name stays in step")

def add_fact(con, eid, field, value, note="", date=None):
    _entity(con, eid)
    note = note or ""
    field, value = store.norm(field), store.norm(value)
    if not field or len(field) > 60 or " " in field and len(field) > 60:
        raise ValueError("a field name is required (for example role, employer, phone)")
    if len(value) > MAX_TEXT or len(note) > MAX_TEXT:
        raise ValueError("too long")
    if date and len(date) >= 4 and not date[:4].isdigit():
        raise ValueError("a date looks like 2026-12-15 (or just a year)")
    if con.execute("SELECT type FROM entities WHERE id=?", (eid,)).fetchone()[0] == "Social" and field in ("platform", "handle"):
        raise ValueError("an account's platform and handle are changed with Edit account")
    note = note or ""
    before = con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (eid,)).fetchone()[0]
    store.add_fact(con, eid, field, value, note=note, date=(date or None), loaded_from="manual", match_basis="manual")
    if con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (eid,)).fetchone()[0] == before:
        raise ValueError("that fact is already recorded (or was deleted by hand earlier)")
    fid = con.execute("SELECT id FROM facts WHERE entity_id=? AND field=? AND value=? AND loaded_from='manual' ORDER BY rowid DESC LIMIT 1", (eid, field, value)).fetchone()
    log(con, eid, "add_fact", field=field, value=value, note=note, date=date)
    return fid[0]

def edit_fact(con, fid, value=None, note=None, date=None, date_end=None):
    """Change a fact by hand. date_end is the end of a span (a title held from date to date_end; 'present' if current)."""
    f = _fact(con, fid)
    _guard_social(con, f)
    new = {"value": store.norm(f["value"] if value is None else value), "note": f["note"] if note is None else note, "date": (f["date"] if date is None else (date or None))}
    old_end = f["date_end"] if "date_end" in f.keys() else None
    end = old_end if date_end is None else (str(date_end).strip() or None)
    if end and end != "present" and not __import__("re").fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", end):
        raise ValueError("an end date is written YYYY, YYYY-MM or YYYY-MM-DD, or present")
    if end != old_end:
        con.execute("UPDATE facts SET date_end=? WHERE id=?", (end, fid))
        log(con, f["entity_id"], "edit_fact", field=f["field"], before={"date_end": old_end}, after={"date_end": end})
    if len(new["value"]) > MAX_TEXT or len(new["note"]) > MAX_TEXT:
        raise ValueError("too long")
    if (new["value"], new["note"], new["date"]) == (f["value"], f["note"], f["date"]):
        return {}
    _tombstone(con, f)
    try:
        con.execute("UPDATE facts SET value=?, note=?, date=? WHERE id=?", (new["value"], new["note"], new["date"], fid))
    except Exception as e:
        raise ValueError("an identical fact already exists on this entity") from e
    con.execute("UPDATE entities SET updated=? WHERE id=?", (store.today(), f["entity_id"]))
    log(con, f["entity_id"], "edit_fact", field=f["field"], before={k: f[k] for k in ("value", "note", "date")}, after=new)
    return new

def delete_fact(con, fid):
    f = _fact(con, fid)
    _guard_social(con, f)
    _tombstone(con, f)
    con.execute("DELETE FROM facts WHERE id=?", (fid,))
    con.execute("UPDATE entities SET updated=? WHERE id=?", (store.today(), f["entity_id"]))
    log(con, f["entity_id"], "delete_fact", field=f["field"], value=f["value"], note=f["note"], date=f["date"], related=f["related_entity_id"], loaded_from=f["loaded_from"])

REFS = (("facts from other entities that point at it", "SELECT COUNT(*) FROM facts WHERE related_entity_id=?1 AND entity_id!=?1"),
        ("connections", "SELECT COUNT(*) FROM links WHERE a_entity_id=?1 OR b_entity_id=?1"),
        ("actions", "SELECT COUNT(*) FROM actions WHERE subject_entity_id=?1 OR to_entity_id=?1"),
        ("board notes", "SELECT COUNT(*) FROM board_notes WHERE entity_id=?1"),
        ("findings", "SELECT COUNT(*) FROM findings WHERE entity_id=?1"),
        ("claims", "SELECT COUNT(*) FROM claims WHERE subject_entity_id=?1"),
        ("photos", "SELECT COUNT(*) FROM entity_photos WHERE entity_id=?1"),
        ("board bands", "SELECT COUNT(*) FROM board_bands WHERE board_id=?1"),
        ("notes on this board", "SELECT COUNT(*) FROM board_notes WHERE board_id=?1 AND entity_id IS NOT ?1"))
# What a forced delete does with each: these are about the record and go with it; everything else stands on its own, so it stays and only stops naming the record.
FORCE_REMOVES = ("connections", "findings", "claims", "photos", "board bands")
REF_TABLES = {"photos": "entity_photos", "board bands": "board_bands"}     # tables an older case may not have yet

def references(con, eid):
    """What still depends on an entity: a name -> count map, only for non-zero entries."""
    out = {}
    for label, sql in REFS:
        if label in REF_TABLES and not _has(con, REF_TABLES[label]):
            continue
        n = con.execute(sql, (eid,)).fetchone()[0]
        if n:
            out[label] = n
    return out

def _has(con, table):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None

def _rows(con, table, where, args):
    cur = con.execute(f"SELECT * FROM {table} WHERE {where}", args)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]

def _force(con, eid, name, actor=""):
    """Clear everything that points at an entity. Connections, findings, claims, photos and board bands are removed, with their comments; actions, board notes and
    other records' facts are kept and stop naming it. Returns (removed, kept): the removed rows in full and what was detached, for the log."""
    from . import caserules, triage
    removed, kept = {}, {}
    for label, table, where, ttype in (("connections", "links", "a_entity_id=?1 OR b_entity_id=?1", "link"), ("findings", "findings", "entity_id=?1", "finding"),
                                       ("claims", "claims", "subject_entity_id=?1", "claim"), ("photos", "entity_photos", "entity_id=?1", ""), ("board bands", "board_bands", "board_id=?1", "")):
        rows = _rows(con, table, where, (eid,)) if _has(con, table) else []
        if not rows:
            continue
        removed[label] = rows
        for r in rows if ttype else ():
            said = _rows(con, "comments", "target_type=? AND target_id=?", (ttype, r["id"]))
            if said:
                removed.setdefault("comments", []).extend(said)
                con.execute("DELETE FROM comments WHERE target_type=? AND target_id=?", (ttype, r["id"]))
            for x in caserules.for_target(con, ttype, r["id"]) if ttype in ("link", "finding") else ():
                caserules.update(con, x["id"], active=False, actor=actor)
        con.execute(f"DELETE FROM {table} WHERE {where}", (eid,))
    for x in caserules.for_target(con, "entity", eid):
        caserules.update(con, x["id"], active=False, actor=actor)
    acts = [r[0] for r in con.execute("SELECT id FROM actions WHERE subject_entity_id=?1 OR to_entity_id=?1", (eid,))]
    for a in acts:
        ref, status = con.execute("SELECT ref, status FROM actions WHERE id=?", (a,)).fetchone()
        con.execute("UPDATE actions SET subject_entity_id=CASE WHEN subject_entity_id=?1 THEN NULL ELSE subject_entity_id END, to_entity_id=CASE WHEN to_entity_id=?1 THEN NULL ELSE to_entity_id END WHERE id=?2", (eid, a))
        triage.log(con, a, f"The record {name} was deleted; this task no longer names it", actor)
        if ref == "NAR-" + eid[:8] and status != "complete":
            triage.set_status(con, a, "complete", actor)                    # a narrative of a record that is gone
    if acts:
        kept["actions"] = acts
    notes = [r[0] for r in con.execute("SELECT id FROM board_notes WHERE entity_id=?1 OR board_id=?1", (eid,))]
    if notes:
        con.execute("UPDATE board_notes SET entity_id=CASE WHEN entity_id=?1 THEN NULL ELSE entity_id END, board_id=CASE WHEN board_id=?1 THEN NULL ELSE board_id END WHERE entity_id=?1 OR board_id=?1", (eid,))
        kept["board notes"] = notes
    for fid, owner, field, value in con.execute("SELECT id, entity_id, field, value FROM facts WHERE related_entity_id=? AND entity_id!=?", (eid, eid)).fetchall():
        if con.execute("UPDATE OR IGNORE facts SET related_entity_id=NULL WHERE id=?", (fid,)).rowcount == 0:
            con.execute("DELETE FROM facts WHERE id=?", (fid,))              # the same fact is already there without the pointer
        log(con, owner, "detach_fact", field=field, value=value, was=name)
        kept.setdefault("facts from other entities", []).append(fid)
    return removed, kept

def delete_entity(con, eid, force=False, actor=""):
    """Delete an entity with its own facts and aliases. Refused while anything else depends on it, unless force is set (see _force). All of it is written to the log first."""
    e = _entity(con, eid)
    refs = references(con, eid)
    if refs and not force:
        raise ValueError("cannot delete: " + ", ".join(f"{n} {k}" for k, n in refs.items()) + ". Join it into another entity, remove those first, or force the delete")
    removed, kept = _force(con, eid, e["name"], actor) if refs else ({}, {})
    facts = [list(r) for r in con.execute("SELECT field, value, note, date, source_evidence FROM facts WHERE entity_id=?", (eid,))]
    tags = [r[0] for r in con.execute("SELECT t.label FROM entity_tags x JOIN tag_defs t ON t.id=x.tag_id WHERE x.entity_id=?", (eid,))] if _has(con, "tag_defs") else []
    log(con, eid, "delete_entity", entity=e, facts=facts, tags=tags, **({"forced_by": actor, "removed": removed, "detached": kept} if refs else {}))
    for t in ("facts", "entity_aliases", "entity_groups", "entity_tags", "address_workflow"):     # its own rows; tags and the address workflow are derived from them
        if _has(con, t):
            con.execute(f"DELETE FROM {t} WHERE entity_id=?", (eid,))
    con.execute("DELETE FROM comments WHERE target_type='entity' AND target_id=?", (eid,))
    con.execute("DELETE FROM entities WHERE id=?", (eid,))
    return {"deleted": e["name"], "facts": len(facts), **({"removed": {k: len(v) for k, v in removed.items()}, "detached": {k: len(v) for k, v in kept.items()}} if refs else {})}

def edit_account(con, eid, platform=None, handle=None):
    """Change an account's platform or handle; its name, key and facts follow."""
    e = _entity(con, eid)
    if e["type"] != "Social":
        raise ValueError("not a social account")
    cur = {f: v for f, v in con.execute("SELECT field, value FROM facts WHERE entity_id=? AND field IN ('platform','handle')", (eid,))}
    plat, h, url = social.parse(platform if platform is not None else cur.get("platform", ""), handle if handle is not None else cur.get("handle", ""))
    key = social.key_of(plat, h)
    if con.execute("SELECT 1 FROM entities WHERE type='Social' AND name_key=? AND id!=?", (key, eid)).fetchone():
        raise ValueError("that account is already recorded; use Join to combine them")
    new_name = f"@{h} ({plat})"
    if new_name == e["name"] and cur.get("platform") == plat and cur.get("handle") == h:
        return {}
    con.execute("UPDATE entities SET name=?, raw_name=?, name_key=?, updated=? WHERE id=?", (new_name, new_name, key, store.today(), eid))
    for field, value in (("platform", plat), ("handle", h)):
        if field in cur:
            con.execute("UPDATE facts SET value=? WHERE entity_id=? AND field=?", (value, eid, field))
        else:
            store.add_fact(con, eid, field, value, loaded_from="manual", match_basis="manual")
    if url:
        con.execute("DELETE FROM facts WHERE entity_id=? AND field='profile_url' AND note LIKE 'constructed%'", (eid,))
        if not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='profile_url'", (eid,)).fetchone():
            store.add_fact(con, eid, "profile_url", url, note="constructed from platform and handle; not a captured page", url=url, loaded_from="manual", match_basis="manual")
    log(con, eid, "social", before=[cur.get("platform"), cur.get("handle")], after=[plat, h], old_name=e["name"], new_name=new_name)
    return {"name": [e["name"], new_name]}

def history(con, eid, limit=100):
    return [{"at": a, "action": b, "detail": json.loads(c or "{}")} for a, b, c in
            con.execute("SELECT at, action, detail FROM entity_edits WHERE entity_id=? ORDER BY at DESC, rowid DESC LIMIT ?", (eid, limit))]
