"""Datastore v2 helpers: entities and facts with generated IDs. Standard library only."""
import re, sqlite3, uuid, datetime
from pathlib import Path

from .names import normalize_name

HERE = Path(__file__).resolve().parent

def connect(db_path):
    """Open (and bring up to date) a case database. A new database is made only inside a case folder that exists: a path whose case folder is missing,
    or that has a part starting with "-" (an option typed where the case belonged, e.g. `--help`), is refused instead of creating a folder by that name."""
    if str(db_path) != ":memory:":
        p = Path(db_path)
        bad = [x for x in p.parts if x.startswith("-")]
        if bad:
            raise ValueError(f"{bad[0]!r} looks like an option, not a case folder: give the case folder's path")
        if not p.exists() and not p.parent.exists() and not p.parent.parent.is_dir():
            raise FileNotFoundError(f"no case folder at {p.parent.parent}: check the path (a new case starts from an existing folder)")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=30)                          # wait for another writer (the UI, a connector run) instead of failing after 5 s
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript((HERE / "schema.sql").read_text())
    _migrate(con)
    return con

def _allow_social(con):
    """Databases made before the Social entity type have a CHECK that refuses it. SQLite cannot alter a CHECK, so rebuild the table the
    documented way: new table, copy every row, drop, rename. Foreign keys are switched off for the swap and verified afterwards."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='entities'").fetchone()
    if not row or "'Social'" in row[0]:
        return
    check = re.search(r"CHECK\s*\(\s*type\s+IN\s*\(([^)]*)\)\s*\)", row[0], re.I)
    if check is None:
        return                                            # no restriction on the type: nothing to relax
    new_sql, n = re.subn(r"CREATE TABLE (IF NOT EXISTS )?[\"`\[]?entities[\"`\]]?", "CREATE TABLE entities_new", row[0], count=1)
    new_sql = new_sql.replace(check.group(0), check.group(0).replace(check.group(1), check.group(1).rstrip() + ",'Social'"), 1)
    if n != 1 or "'Social'" not in new_sql:
        raise RuntimeError("cannot upgrade the entities table: unexpected definition")
    con.commit()
    con.execute("PRAGMA foreign_keys=OFF")
    try:
        con.execute("BEGIN")
        con.execute("DROP TABLE IF EXISTS entities_new")
        con.execute(new_sql)
        con.execute("INSERT INTO entities_new SELECT * FROM entities")
        con.execute("DROP TABLE entities")
        con.execute("ALTER TABLE entities_new RENAME TO entities")
        con.execute("CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(type, name)")
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError(f"upgrading the entities table broke {len(bad)} references; nothing was changed")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.execute("PRAGMA foreign_keys=ON")

def _allow_rumored(con):
    """Databases made before the rumored link status have a CHECK that refuses it: rebuild the links table the same way (new table, copy, drop, rename)."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='links'").fetchone()
    if not row or "'rumored'" in row[0] or "'unverified')" not in row[0]:
        return
    new_sql, n = re.subn(r"CREATE TABLE (IF NOT EXISTS )?[\"`\[]?links[\"`\]]?", "CREATE TABLE links_new", row[0], count=1)
    new_sql = new_sql.replace("'unverified')", "'unverified','rumored')", 1)
    if n != 1:
        raise RuntimeError("cannot upgrade the links table: unexpected definition")
    cols = ",".join(r[1] for r in con.execute("PRAGMA table_info(links)"))
    con.commit()
    con.execute("PRAGMA foreign_keys=OFF")
    try:
        con.execute("BEGIN")
        con.execute("DROP TABLE IF EXISTS links_new")
        con.execute(new_sql)
        con.execute(f"INSERT INTO links_new({cols}) SELECT {cols} FROM links")
        con.execute("DROP TABLE links")
        con.execute("ALTER TABLE links_new RENAME TO links")
        if con.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("upgrading the links table broke references; nothing was changed")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.execute("PRAGMA foreign_keys=ON")

def _allow_on_hold(con):
    """Databases made before the On hold or With agency status have a CHECK that refuses them: rebuild the actions table (new table, copy, drop, rename)."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='actions'").fetchone()
    if not row or "with_agency" in row[0] or "'complete'" not in row[0]:
        return
    new_sql, n = re.subn(r"CREATE TABLE (IF NOT EXISTS )?[\"`\[]?actions[\"`\]]?", "CREATE TABLE actions_new", row[0], count=1)
    new_sql = new_sql.replace("'complete','on_hold')", "'complete','on_hold','with_agency')", 1) if "'on_hold'" in new_sql else new_sql.replace("'complete')", "'complete','on_hold','with_agency')", 1)
    if n != 1 or "with_agency" not in new_sql:
        raise RuntimeError("cannot upgrade the actions table: unexpected definition")
    cols = [r[1] for r in con.execute("PRAGMA table_info(actions)")]
    idx = [r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='actions' AND sql IS NOT NULL")]
    con.commit()
    con.execute("PRAGMA foreign_keys=OFF")
    try:
        con.execute("BEGIN")
        con.execute("DROP TABLE IF EXISTS actions_new")
        con.execute(new_sql)
        cl = ",".join(cols)
        con.execute(f"INSERT INTO actions_new({cl}) SELECT {cl} FROM actions")
        con.execute("DROP TABLE actions")
        con.execute("ALTER TABLE actions_new RENAME TO actions")
        for s in idx:
            con.execute(s)
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError(f"upgrading the actions table broke {len(bad)} references; nothing was changed")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.execute("PRAGMA foreign_keys=ON")

def _allow_reference_only_rules(con):
    """Databases made before the 'reference only' case rule have a CHECK that refuses it: rebuild case_rules (new table, copy, drop, rename)."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='case_rules'").fetchone()
    if not row or "reference_only" in row[0] or "'withhold_field')" not in row[0]:
        return
    new_sql, n = re.subn(r"CREATE TABLE (IF NOT EXISTS )?[\"`\[]?case_rules[\"`\]]?", "CREATE TABLE case_rules_new", row[0], count=1)
    new_sql = new_sql.replace("'withhold_field')", "'withhold_field','reference_only')", 1)
    if n != 1 or "reference_only" not in new_sql:
        raise RuntimeError("cannot upgrade the case_rules table: unexpected definition")
    cols = [r[1] for r in con.execute("PRAGMA table_info(case_rules)")]
    idx = [r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='case_rules' AND sql IS NOT NULL")]
    con.commit()
    try:
        con.execute("BEGIN")
        con.execute("DROP TABLE IF EXISTS case_rules_new")
        con.execute(new_sql)
        cl = ",".join(cols)
        con.execute(f"INSERT INTO case_rules_new({cl}) SELECT {cl} FROM case_rules")
        con.execute("DROP TABLE case_rules")
        con.execute("ALTER TABLE case_rules_new RENAME TO case_rules")
        for x in idx:
            con.execute(x)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

def _allow_findings_in_enrichments(con):
    """Databases made before the AI pass could propose findings have a CHECK that allows only fact and link: rebuild ai_enrichments (new table, copy, drop, rename)."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='ai_enrichments'").fetchone()
    if not row or "'finding'" in row[0] or "'fact','link'" not in row[0]:
        return
    new_sql, n = re.subn(r"CREATE TABLE (IF NOT EXISTS )?[\"`\[]?ai_enrichments[\"`\]]?", "CREATE TABLE ai_enrichments_new", row[0], count=1)
    new_sql = new_sql.replace("'fact','link'", "'fact','link','finding'", 1)
    if n != 1 or "'finding'" not in new_sql:
        raise RuntimeError("cannot upgrade the ai_enrichments table: unexpected definition")
    cols = ",".join(r[1] for r in con.execute("PRAGMA table_info(ai_enrichments)"))
    idx = [r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='ai_enrichments' AND sql IS NOT NULL")]
    con.commit()
    con.execute("PRAGMA foreign_keys=OFF")
    try:
        con.execute("BEGIN")
        con.execute("DROP TABLE IF EXISTS ai_enrichments_new")
        con.execute(new_sql)
        con.execute(f"INSERT INTO ai_enrichments_new({cols}) SELECT {cols} FROM ai_enrichments")
        con.execute("DROP TABLE ai_enrichments")
        con.execute("ALTER TABLE ai_enrichments_new RENAME TO ai_enrichments")
        for q in idx:
            con.execute(q)
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError(f"upgrading ai_enrichments broke {len(bad)} references; nothing was changed")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.execute("PRAGMA foreign_keys=ON")

def _backfill_created(con):
    """Tasks made before the created column: the earliest date known for each (its history's dates, its sent date, its last update)."""
    iso = re.compile(r"^\d{4}-\d{2}-\d{2}")
    dates = {}
    have = [c for c in ("sent_date", "updated") if c in {r[1] for r in con.execute("PRAGMA table_info(actions)")}]
    for aid, *ds in con.execute(f"SELECT {', '.join(['id'] + have)} FROM actions WHERE created IS NULL"):
        dates[aid] = [d[:10] for d in ds if d and iso.match(d)]
    for aid, a, b in con.execute("SELECT action_id, event_date, created FROM action_events"):
        if aid in dates:
            dates[aid] += [d[:10] for d in (a, b) if d and iso.match(d)]
    con.executemany("UPDATE actions SET created=? WHERE id=?", [(min(ds), aid) for aid, ds in dates.items() if ds])

def _migrate(con):
    """Bring a database made by an earlier version up to date (columns added later)."""
    _allow_social(con)
    cols = {r[1] for r in con.execute("PRAGMA table_info(entities)")}
    for c in ("raw_name", "name_key"):
        if c not in cols:
            con.execute(f"ALTER TABLE entities ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
    con.execute("CREATE INDEX IF NOT EXISTS idx_entities_key ON entities(type, name_key)")
    # full-text index over stored evidence text (external content: it adds an index, not a copy of the text)
    acols = {r[1] for r in con.execute("PRAGMA table_info(actions)")}
    for c, ddl in (("due_date", "TEXT"), ("due_basis", "TEXT NOT NULL DEFAULT ''"), ("jurisdiction", "TEXT NOT NULL DEFAULT ''"),
                   ("next_step", "TEXT NOT NULL DEFAULT ''"), ("last_contact", "TEXT"), ("closed_date", "TEXT"), ("portal_ref", "TEXT NOT NULL DEFAULT ''"),
                   ("ai_class", "TEXT NOT NULL DEFAULT ''"), ("ai_class_basis", "TEXT NOT NULL DEFAULT ''"), ("ai_state", "TEXT NOT NULL DEFAULT ''"),
                   ("ai_result", "TEXT NOT NULL DEFAULT ''"), ("ai_at", "TEXT"), ("review_state", "TEXT NOT NULL DEFAULT ''"), ("assignee", "TEXT NOT NULL DEFAULT ''"), ("priority", "TEXT NOT NULL DEFAULT ''"),
                   ("parent_id", "TEXT REFERENCES actions(id) ON DELETE SET NULL"), ("created", "TEXT")):
        if acols and c not in acols:
            con.execute(f"ALTER TABLE actions ADD COLUMN {c} {ddl}")
            if c == "created":
                _backfill_created(con)
    if acols:
        con.execute("CREATE INDEX IF NOT EXISTS idx_actions_parent ON actions(parent_id)")
    _allow_on_hold(con)
    if acols:                                       # after any rebuild of the table (a rebuild drops its triggers)
        con.execute("""CREATE TRIGGER IF NOT EXISTS actions_created AFTER INSERT ON actions WHEN NEW.created IS NULL
                       BEGIN UPDATE actions SET created=date('now','localtime') WHERE id=NEW.id; END""")
    _allow_findings_in_enrichments(con)
    _allow_reference_only_rules(con)
    fcols = {r[1] for r in con.execute("PRAGMA table_info(findings)")}
    if fcols and "status_manual" not in fcols:
        con.execute("ALTER TABLE findings ADD COLUMN status_manual INTEGER NOT NULL DEFAULT 0")     # 1 = a person set the status; a reload of the source file keeps it
    fcols_ = {r[1] for r in con.execute("PRAGMA table_info(facts)")}
    if fcols_ and "date_end" not in fcols_:
        con.execute("ALTER TABLE facts ADD COLUMN date_end TEXT")                       # the end of a span: a title held from date to date_end ('present' if current)
    ccols = {r[1] for r in con.execute("PRAGMA table_info(comments)")}
    if ccols and "kind" not in ccols:
        con.execute("ALTER TABLE comments ADD COLUMN kind TEXT NOT NULL DEFAULT 'human'")
    for c in ("image_path", "image_mime", "image_alt", "image_ocr"):                    # image comments (commentimg.py)
        if ccols and c not in ccols:
            con.execute(f"ALTER TABLE comments ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
    ecols = {r[1] for r in con.execute("PRAGMA table_info(action_events)")}
    if ecols and "actor" not in ecols:
        con.execute("ALTER TABLE action_events ADD COLUMN actor TEXT NOT NULL DEFAULT ''")
    bcols = {r[1] for r in con.execute("PRAGMA table_info(board_notes)")}
    for c, ddl in (("board_id", "TEXT REFERENCES entities(id)"), ("event_kind", "TEXT NOT NULL DEFAULT ''")):
        if bcols and c not in bcols:
            con.execute(f"ALTER TABLE board_notes ADD COLUMN {c} {ddl}")
    con.execute("CREATE INDEX IF NOT EXISTS idx_board_notes_board ON board_notes(board_id, kind, meeting_date)")
    lcols = {r[1] for r in con.execute("PRAGMA table_info(links)")}
    if "confidence" in lcols:                      # links first stored a confidence; they now carry a documented status, a basis and source pages
        for c, ddl in (("status", "TEXT NOT NULL DEFAULT 'unverified'"), ("basis", "TEXT NOT NULL DEFAULT ''"), ("urls", "TEXT NOT NULL DEFAULT ''")):
            if c not in lcols:
                con.execute(f"ALTER TABLE links ADD COLUMN {c} {ddl}")
        con.execute("UPDATE links SET status=CASE confidence WHEN 'high' THEN 'confirmed' WHEN 'medium' THEN 'self_reported' ELSE 'unverified' END")
        con.execute("UPDATE links SET basis=note WHERE basis='' AND note!=''")
        con.execute("ALTER TABLE links DROP COLUMN confidence")
    _allow_rumored(con)
    vcols = {r[1] for r in con.execute("PRAGMA table_info(evidence)")}
    if vcols and "ai_reviewed" not in vcols:          # when the AI pass last reviewed each item; filled in from the review tasks already done
        con.execute("ALTER TABLE evidence ADD COLUMN ai_reviewed TEXT")
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='actions'").fetchone():
            con.execute("""UPDATE evidence SET ai_reviewed=(SELECT substr(MAX(a.ai_at),1,10) FROM actions a WHERE a.ref='DOC-'||evidence.ev_id AND a.ai_state='done' AND a.ai_at IS NOT NULL)""")
    if {r[1] for r in con.execute("PRAGMA table_info(facts)")} and con.execute("SELECT 1 FROM sqlite_master WHERE name='entities'").fetchone():
        mirror_eins(con)                           # organizations' EINs show as their official ID (older databases stored them only as ein)
    fresh_fts = con.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_fts'").fetchone() is None
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS evidence_fts USING fts5(text_md, content='evidence_files', tokenize='unicode61 remove_diacritics 2')")
    # aliases made by an earlier version of join were stored as facts; they now live in entity_aliases
    for fid, eid, val, note, ref in con.execute("SELECT id, entity_id, value, note, record_ref FROM facts WHERE loaded_from='merge' AND field='alias'").fetchall():
        add_alias(con, eid, val, "merge", ref, note)
        con.execute("DELETE FROM facts WHERE id=?", (fid,))
    con.commit()
    if fresh_fts and con.execute("SELECT 1 FROM evidence_files WHERE text_md IS NOT NULL LIMIT 1").fetchone():
        rebuild_search(con)                       # an older database gets its text indexed the first time it is opened

def rebuild_search(con):
    """Re-index the stored evidence text. Cheap (tens of MB of text); call after loading evidence."""
    con.execute("INSERT INTO evidence_fts(evidence_fts) VALUES('rebuild')")
    con.commit()

def new_id():
    return str(uuid.uuid4())

def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip())

def today():
    return datetime.date.today().isoformat()

def _merge_ev(old, new):
    parts = [p.strip() for p in (old or "").split(";") if p.strip()]
    for p in [p.strip() for p in (new or "").split(";") if p.strip()]:
        if p not in parts:
            parts.append(p)
    return "; ".join(parts)

def add_entity(con, type_, name, description="", evidence=""):
    eid = new_id()
    raw = norm(name)
    display, key = normalize_name(raw) if type_ == "Person" else (raw, "")
    if type_ == "Address":
        from . import addresses
        key = addresses.normalize(raw)["key"]
    con.execute("INSERT INTO entities(id,type,name,raw_name,name_key,description,source_evidence,updated) VALUES (?,?,?,?,?,?,?,?)",
                (eid, type_, display or raw, raw, key, description, evidence, today()))
    return eid

def touch_entity(con, eid, evidence="", description=""):
    row = con.execute("SELECT source_evidence, description FROM entities WHERE id=?", (eid,)).fetchone()
    ev = _merge_ev(row[0], evidence)
    desc = row[1] or description
    if ev != row[0] or desc != row[1]:
        con.execute("UPDATE entities SET source_evidence=?, description=?, updated=? WHERE id=?", (ev, desc, today(), eid))

def add_fact(con, entity_id, field, value="", note="", date=None, evidence="", url="", tier="",
             related=None, record_ref="", match_basis="", loaded_from="", date_end=None):
    if field == "alias" and value and con.execute("SELECT type FROM entities WHERE id=?", (entity_id,)).fetchone()[0] == "Person":
        value = normalize_name(str(value))[0] or value        # aliases of people are names: same display rules
    if con.execute("SELECT 1 FROM fact_tombstones WHERE entity_id=? AND field=? AND value=? AND date=? AND related=? AND record_ref=? AND loaded_from=? AND note=?",
                   (entity_id, field, norm(str(value)) if value is not None else "", date or "", related or "", record_ref, loaded_from, note)).fetchone():
        return                                     # the user corrected or deleted this exact fact by hand; loading the source again must not bring it back
    cur = con.execute("""INSERT OR IGNORE INTO facts(id,entity_id,field,value,note,date,source_evidence,source_url,tier,
                   related_entity_id,record_ref,match_basis,loaded_from) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (new_id(), entity_id, field, norm(str(value)) if value is not None else "", note, date or None,
                 evidence, url, tier, related, record_ref, match_basis, loaded_from))
    if cur.rowcount > 0 and date_end:              # the end of a span, kept out of the unique key
        con.execute("UPDATE facts SET date_end=? WHERE rowid=?", (date_end, cur.lastrowid))
    if cur.rowcount > 0:   # only a real change moves the last-update date
        con.execute("UPDATE entities SET updated=? WHERE id=?", (today(), entity_id))
    if field == "ein":
        _ein_as_official_id(con, entity_id, value, date, evidence, url, tier, record_ref, match_basis, loaded_from)

EIN_NOTE = "Federal EIN, shown as this record's official ID (the same field as an educator's state ID) so records can be checked and merged on it."


def ein_display(value):
    """A 9-digit EIN as 12-3456789, or '' when the value is not one."""
    d = re.sub(r"\D", "", str(value or ""))
    return f"{d[:2]}-{d[2:]}" if len(d) == 9 and d != "000000000" else ""


def _ein_as_official_id(con, entity_id, value, date=None, evidence="", url="", tier="", record_ref="", match_basis="", loaded_from=""):
    """An organization's EIN is its official ID: copy it into state_id, the field the record list, duplicate check and merge compare.
    People are left alone (an EIN on a person is a sole proprietor's, not their identity)."""
    ein = ein_display(value)
    row = con.execute("SELECT type FROM entities WHERE id=?", (entity_id,)).fetchone()
    if not ein or not row or row[0] == "Person":
        return
    if con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='state_id' AND value=?", (entity_id, ein)).fetchone():
        return
    add_fact(con, entity_id, "state_id", ein, note=EIN_NOTE, date=date, evidence=evidence, url=url, tier=tier,
             record_ref=record_ref, match_basis=match_basis or "ein", loaded_from=loaded_from)


def mirror_eins(con):
    """Give every organization that has an ein fact the matching official ID (state_id). Returns how many were added."""
    rows = con.execute("""SELECT f.entity_id, f.value, f.date, f.source_evidence, f.source_url, f.tier, f.record_ref, f.match_basis, f.loaded_from
                          FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field='ein' AND e.type!='Person'""").fetchall()
    before = con.execute("SELECT COUNT(*) FROM facts WHERE field='state_id'").fetchone()[0]
    for r in rows:
        _ein_as_official_id(con, *r)
    return con.execute("SELECT COUNT(*) FROM facts WHERE field='state_id'").fetchone()[0] - before

def by_identifier(con, field, value):
    r = con.execute("SELECT entity_id FROM facts WHERE field=? AND value=? LIMIT 1", (field, value)).fetchone()
    return r[0] if r else None

def add_alias(con, entity_id, alias, source="manual", source_ref="", note=""):
    """Record another name for a person. Returns True when it was new. A name equal to the person's own name is not an alias."""
    alias = norm(alias)
    own = con.execute("SELECT name, raw_name FROM entities WHERE id=?", (entity_id,)).fetchone()
    if not alias or own is None or alias in (own[0], own[1]):
        return False
    cur = con.execute("INSERT OR IGNORE INTO entity_aliases(id,entity_id,alias,alias_key,source,source_ref,note,created) VALUES (?,?,?,?,?,?,?,?)",
                      (new_id(), entity_id, alias, normalize_name(alias)[1], source, source_ref, note, today()))
    return cur.rowcount > 0

def persons_named(con, name):
    """Every Person whose name or recorded alias matches, ignoring case, punctuation, hyphens and "Last, First" order."""
    key = normalize_name(norm(name))[1]
    if not key:
        return []
    ids = [r[0] for r in con.execute("SELECT id FROM entities WHERE type='Person' AND name_key=?", (key,))]
    ids += [r[0] for r in con.execute("SELECT a.entity_id FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type='Person' AND a.alias_key=?", (key,))]
    return list(dict.fromkeys(ids))

def person(con, name, state_id="", evidence="", description="", loaded_from=""):
    """Find or create a Person. Returns (entity_id, match_basis).
    state_id wins. Without one: exactly one same-name Person -> reuse (name-exact); none -> new name-only entity;
    several -> NEVER merge: attach to the entity flagged as the unassigned bucket for that name."""
    raw = norm(name)
    name = normalize_name(raw)[0] or raw
    state_id = norm(state_id)
    if state_id:
        eid = by_identifier(con, "state_id", state_id)
        if eid:
            touch_entity(con, eid, evidence)
            return eid, "state_id"
        # same name exists with no state_id yet -> adopt the ID onto it rather than splitting one person in two
        cands = [e for e in persons_named(con, name)
                 if not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='state_id'", (e,)).fetchone()]
        if len(cands) == 1 and len(persons_named(con, name)) == 1:
            eid = cands[0]
            add_fact(con, eid, "state_id", state_id, evidence=evidence, match_basis="adopted-onto-name-only", loaded_from=loaded_from)
            touch_entity(con, eid, evidence)
            return eid, "state_id"
        eid = add_entity(con, "Person", raw, description, evidence)
        add_fact(con, eid, "state_id", state_id, evidence=evidence, match_basis="state_id", loaded_from=loaded_from)
        return eid, "state_id"
    al = {r[0] for r in con.execute("SELECT entity_id FROM facts WHERE field='alias' AND value=?", (name,))}
    if len(al) == 1:
        e = al.pop()
        touch_entity(con, e, evidence)
        return e, "alias"
    ids = persons_named(con, name)
    if len(ids) == 1:
        touch_entity(con, ids[0], evidence)
        return ids[0], "name-exact"
    if len(ids) == 0:
        eid = add_entity(con, "Person", raw, description or "Name only; identity not verified (no state ID).", evidence)
        return eid, "name-only-new"
    # several people share this name: use/create the bucket
    for e in ids:
        if con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='bucket'", (e,)).fetchone():
            return e, "name-ambiguous"
    eid = add_entity(con, "Person", raw, "AMBIGUOUS NAME: several people share this name; facts here are unassigned.", evidence)
    add_fact(con, eid, "bucket", "unassigned", loaded_from=loaded_from)
    return eid, "name-ambiguous"

def named(con, type_, name, description="", evidence=""):
    """Business / Address: reuse by exact (type, name), else create."""
    name = norm(name)
    r = con.execute("SELECT id FROM entities WHERE type=? AND name=?", (type_, name)).fetchone()
    if r is None and type_ == "Address":                            # the same place written another way is the same Address
        from . import addresses
        found = addresses.find(con, name)
        r = (found,) if found else None
    if r is None and type_ == "Business":                           # a name joined into another business (an alias) is that business: do not recreate it after a merge
        r = con.execute("SELECT a.entity_id FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type='Business' AND (a.alias_key=? OR lower(a.alias)=lower(?)) LIMIT 1",
                        (normalize_name(name)[1], name)).fetchone()
    if r:
        touch_entity(con, r[0], evidence)
        return r[0]
    return add_entity(con, type_, name, description, evidence)

def upsert_board_note(con, loaded_from, record_ref, kind, meeting_date, title="", body_md="", meeting_type="", item_ref="",
                      result="", counts=(None, None, None, None), ballots_json="", evidence="", url="", tier="", entity_id=None,
                      mover="", seconder="", board_id=None, event_kind=""):
    """One row per (loaded_from, record_ref); reruns update the row in place (including the roll call and counts)."""
    con.execute("""INSERT INTO board_notes(id,kind,meeting_date,meeting_type,item_ref,title,body_md,mover,seconder,result,yes_n,no_n,
                   abstain_n,absent_n,ballots_json,entity_id,source_evidence,source_url,tier,record_ref,updated,loaded_from,board_id,event_kind)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(loaded_from,record_ref) DO UPDATE SET title=excluded.title, body_md=excluded.body_md,
                   result=excluded.result, source_evidence=excluded.source_evidence, source_url=excluded.source_url,
                   mover=excluded.mover, seconder=excluded.seconder, yes_n=excluded.yes_n, no_n=excluded.no_n, abstain_n=excluded.abstain_n,
                   absent_n=excluded.absent_n, ballots_json=excluded.ballots_json,
                   board_id=COALESCE(excluded.board_id, board_id), event_kind=CASE WHEN excluded.event_kind!='' THEN excluded.event_kind ELSE event_kind END,
                   updated=CASE WHEN body_md!=excluded.body_md OR title!=excluded.title OR ballots_json!=excluded.ballots_json THEN excluded.updated ELSE updated END""",
                (new_id(), kind, meeting_date, meeting_type, item_ref, title, body_md, mover, seconder, result, *counts,
                 ballots_json, entity_id, evidence, url, tier, record_ref, today(), loaded_from, board_id, event_kind))
