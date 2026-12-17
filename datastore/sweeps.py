"""Staff sweeps: check every person on a list (a staff directory, a board roster, a list of coaches) against a licensing source. Standard library only.

    1. add the list        a roster file (CSV, or the HTML table of a captured staff directory) becomes rows in sweep_members. Name variants
                           (table name_variants) are applied first, and the sweep's title filters decide who is in it.
    2. identify            each person is tied to one state ID, in this order, and the reason is kept (match_basis) with a line in sweep_events:
                             a. a Person already in the case with that exact name and exactly one state ID;
                             b. a state ID printed next to the name in the case's own evidence text (board agendas often print it), used only when the
                                licensing source says the ID belongs to someone with that surname (agencies print wrong IDs);
                             c. the licensing source's name search: one exact match is used; several make the person `ambiguous` (the candidates are kept
                                for a person to choose); none makes them `no_record`.
                           A person's own choice (match_manual) is never changed by these steps.
    3. look up             the job connector tools/staff-sweep runs the source's connector for the identified people (only records not already in the case
                           are filed), so profiles land as ordinary evidence and facts.
    4. assess              from the facts: public discipline, a credential under formal action, a school year worked with no valid credential, or a job
                           title whose usual credential (table role_rules) the person does not currently hold. `ok` when none.
    5. watch               run the job again on a schedule: when a later check changes someone's flag, the sweep's Triage task gets a sub-task listing who
                           changed. The first check opens nothing: the sweep page is where the first results are read.

Nothing here decides that a person did anything wrong: a flag says what the public record shows, for a person to read."""
import csv, datetime as dt, html, io, json, re
from . import store, triage

MATCHES = ("pending", "matched", "ambiguous", "no_record", "excluded")
REVIEWS = ("", "open", "cleared", "concern", "historical")
FLAGS = ("ok", "discipline", "credential_action", "license_gap", "no_role_credential")
ID_RE = re.compile(r"\b([A-Z]{2}\d{7})\b")
ACTION = re.compile(r"revo[kc]|suspen|surrender|denied|ineligib|reprimand|admonish|nullif|\bvoid|annul|rescind|limitation|probation", re.I)
SUFFIX = re.compile(r"\s+(jr|sr|ii|iii|iv)\.?$", re.I)

# Usual credential by job title (Ohio educator titles). Seeded into role_rules once; edit them on the Sweeps page.
DEFAULT_RULES = [
    (r"SCHOOL NURSE", r"School Nurse|Nurse Registration", ""),
    (r"PSYCHOLOGIST", r"School Psychologist", ""),
    (r"SCHOOL COUNSELOR", r"School Counselor", "a counselor-titled social worker may hold a Social Worker registration instead"),
    (r"SOCIAL WORKER", r"School Social Worker|Social Worker Registration", ""),
    (r"SPEECH", r"Speech", ""),
    (r"OCCUPATIONAL THERAPIST|PHYSICAL THERAPIST", r"Therap", ""),
    (r"AUDIOLOG", r"Audiolog", ""),
    (r"COACH|ADVISOR|DIRECTOR OF BANDS|BAND DIRECTOR", r"Pupil Activity|License|Certificate", "Ohio requires a Pupil Activity Program permit for coaches and activity advisors"),
    (r"PARAPROFESSIONAL|^PARA\b", r"Aide|Paraprofessional|License|Certificate", ""),
    (r"SUBSTITUTE", r"Substitute|License|Certificate", ""),
    (r"INTERPRETER", r"Interpreter", ""),
    (r"TEACHER|INTERVENTION SPECIALIST|LIBRARIAN", r"License|Certificate|Permit", ""),
    (r"^PRINCIPAL|ASSISTANT PRINCIPAL", r"Principal|Superintendent", ""),
    (r"^SUPERINTENDENT", r"Superintendent", ""),
    (r"^TREASURER", r"Treasurer", ""),
]

def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")

def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40]

def _event(con, sweep_id, member_id, kind, text, actor=""):
    con.execute("INSERT INTO sweep_events(sweep_id,member_id,at,kind,text,actor) VALUES (?,?,?,?,?,?)", (sweep_id, member_id, now(), kind, text[:2000], actor or ""))

# ---- sweeps ------------------------------------------------------------------------------------------------------------------------------------

def get(con, key):
    """A sweep by id or name, as a dict, or None."""
    r = con.execute("SELECT * FROM sweeps WHERE id=? OR name=?", (key, key)).fetchone()
    if r is None:
        return None
    return dict(zip([d[0] for d in con.execute("SELECT * FROM sweeps LIMIT 0").description], r))

def create(con, name, title="", description="", title_filter="", exclude_filter="", source="oh-educator-core", actor=""):
    name = slug(name)
    if not name:
        raise ValueError("give the sweep a short name")
    if name in ("lists", "variants", "rules", "member"):
        raise ValueError(f"{name} is a word the page uses: choose another name")
    if con.execute("SELECT 1 FROM sweeps WHERE name=?", (name,)).fetchone():
        raise ValueError(f"there is already a sweep named {name}")
    for p in (title_filter, exclude_filter):
        _check_regex(p)
    seed_rules(con)
    sid = store.new_id()
    title = title or name
    aid = store.new_id()
    con.execute("""INSERT INTO actions(id,ref,kind,title,sent_date,status,status_text,status_basis,next_step,updated,loaded_from,ai_class,ai_class_basis)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (aid, f"SWEEP-{name}", "follow_up", f"Staff sweep: {title}", store.today(), "pending", "Sweep set up", "manual",
                 "Add the roster on Workflows > Sweeps, identify the people, run the check and review the flags.", store.today(), "sweeps", "human", "manual"))
    con.execute("INSERT INTO sweeps(id,name,title,description,title_filter,exclude_filter,source,action_id,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (sid, name, title, description, title_filter or "", exclude_filter or "", source, aid, now(), now()))
    triage.log(con, aid, f"Sweep {name} created", actor)
    return sid

def _check_regex(p):
    try:
        re.compile(p or "")
    except re.error as e:
        raise ValueError(f"not a valid pattern: {p} ({e})")

def counts(con, sweep_id):
    out = {m: 0 for m in MATCHES}
    out.update({r[0]: r[1] for r in con.execute("SELECT match, COUNT(*) FROM sweep_members WHERE sweep_id=? GROUP BY match", (sweep_id,))})
    flags = {}
    for (f,) in con.execute("SELECT flag FROM sweep_members WHERE sweep_id=? AND flag!=''", (sweep_id,)):
        for x in f.split(","):
            flags[x] = flags.get(x, 0) + 1
    out["flags"] = flags
    out["total"] = sum(out[m] for m in MATCHES)
    out["reviewed"] = con.execute("SELECT COUNT(*) FROM sweep_members WHERE sweep_id=? AND review_status NOT IN ('','open')", (sweep_id,)).fetchone()[0]
    return out

# ---- rules and name variants ---------------------------------------------------------------------------------------------------------------------

def seed_rules(con):
    if not con.execute("SELECT 1 FROM role_rules LIMIT 1").fetchone():
        con.executemany("INSERT INTO role_rules(title_pattern,credential_pattern,note) VALUES (?,?,?)", DEFAULT_RULES)

def rules(con):
    return [{"id": r[0], "title_pattern": r[1], "credential_pattern": r[2], "note": r[3]} for r in con.execute("SELECT id,title_pattern,credential_pattern,note FROM role_rules ORDER BY id")]

def save_rule(con, title_pattern, credential_pattern, note="", rule_id=None):
    _check_regex(title_pattern); _check_regex(credential_pattern)
    if not title_pattern.strip() or not credential_pattern.strip():
        raise ValueError("a rule needs a job-title pattern and a credential pattern")
    if rule_id:
        con.execute("UPDATE role_rules SET title_pattern=?, credential_pattern=?, note=? WHERE id=?", (title_pattern, credential_pattern, note, rule_id))
        return int(rule_id)
    return con.execute("INSERT INTO role_rules(title_pattern,credential_pattern,note) VALUES (?,?,?)", (title_pattern, credential_pattern, note)).lastrowid

def variants(con):
    return {r[0].lower(): r[1] for r in con.execute("SELECT alias, canonical FROM name_variants")}

def save_variant(con, alias, canonical, note=""):
    a, c = " ".join((alias or "").split()), " ".join((canonical or "").split())
    if "," not in a or "," not in c:
        raise ValueError("write both names as Last, First")
    if a.lower() == c.lower():
        raise ValueError("the variant and the name are the same")
    con.execute("INSERT INTO name_variants(alias,canonical,note,created) VALUES (?,?,?,?) ON CONFLICT(alias) DO UPDATE SET canonical=excluded.canonical, note=excluded.note",
                (a, c, note or "", store.today()))

# ---- roster ------------------------------------------------------------------------------------------------------------------------------------------

HEAD = {"last": ("last", "last name", "lastname", "surname"), "first": ("first", "first name", "firstname", "given name"),
        "name": ("name", "full name", "employee", "staff", "person"), "title": ("title", "position", "job title", "role", "positions", "assignment"),
        "location": ("location", "building", "school", "site", "department", "work location")}

def split_name(name):
    """'Last, First M.' or 'First M. Last' -> (last, first). Generation suffixes are dropped."""
    n = " ".join((name or "").split())
    if "," in n:
        last, first = [x.strip() for x in n.split(",", 1)]
    else:
        toks = n.split()
        if len(toks) < 2:
            return n, ""
        if SUFFIX.search(n):
            toks = toks[:-1]
        last, first = toks[-1], " ".join(toks[:-1])
    return SUFFIX.sub("", last).strip(), first.strip()

def _map_header(header):
    low = [" ".join(h.strip().lower().replace("_", " ").split()) for h in header]
    out = {}
    for key, names in HEAD.items():
        for i, h in enumerate(low):
            if h in names and key not in out:
                out[key] = i
    return out

def parse_roster(data, filename=""):
    """Rows {last, first, title, location, extra} from a CSV file or an HTML page holding a table. Raises ValueError when no names are found."""
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    if filename.lower().endswith((".html", ".htm")) or re.search(r"<table", text[:200000], re.I):
        grid = []
        cell = lambda x: " ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)).split())
        for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", text):
            grid.append([cell(c) for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)])
        grid = [g for g in grid if any(g)]
    else:
        grid = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if not grid:
        raise ValueError("the file holds no rows")
    cols = _map_header(grid[0])
    if not ({"last", "first"} <= cols.keys() or "name" in cols):
        raise ValueError("the first row must name the columns: Last and First (or Name), and optionally Title and Location")
    out = []
    for r in grid[1:]:
        r = r + [""] * (len(grid[0]) - len(r))
        if "last" in cols:
            last, first = r[cols["last"]].strip(), r[cols["first"]].strip() if "first" in cols else ""
        else:
            last, first = split_name(r[cols["name"]])
        if not last:
            continue
        used = set(cols.values())
        extra = {grid[0][i].strip(): v for i, v in enumerate(r) if i not in used and i < len(grid[0]) and v.strip() and grid[0][i].strip()}
        out.append({"last": last, "first": first, "title": r[cols["title"]].strip() if "title" in cols else "",
                    "location": r[cols["location"]].strip() if "location" in cols else "", "extra": extra})
    if not out:
        raise ValueError("no names found under the Last/First or Name column")
    return out

def add_members(con, sweep_id, rows, actor=""):
    """Add roster rows to a sweep. Returns {added, filtered, already}."""
    s = get(con, sweep_id)
    if s is None:
        raise ValueError("no such sweep")
    inc = re.compile(s["title_filter"], re.I) if s["title_filter"] else None
    exc = re.compile(s["exclude_filter"], re.I) if s["exclude_filter"] else None
    var = variants(con)
    out = {"added": 0, "filtered": 0, "already": 0}
    for r in rows:
        title = " ".join(str(r.get("title") or "").split())
        if (inc and not inc.search(title)) or (exc and exc.search(title)):
            out["filtered"] += 1
            continue
        last, first = " ".join(str(r["last"]).split()), " ".join(str(r.get("first") or "").split())
        written, roster_name = f"{last}, {first}", ""
        if written.lower() in var:
            roster_name = written
            last, first = split_name(var[written.lower()])
        mid = store.new_id()
        cur = con.execute("""INSERT OR IGNORE INTO sweep_members(id,sweep_id,last,first,title,location,roster_name,extra,updated)
                             VALUES (?,?,?,?,?,?,?,?,?)""", (mid, s["id"], last, first, title, " ".join(str(r.get("location") or "").split()), roster_name,
                                                             json.dumps(r.get("extra") or {}, sort_keys=True) if r.get("extra") else "", now()))
        if cur.rowcount:
            out["added"] += 1
            _event(con, s["id"], mid, "added", "added from the roster" + (f" (written there as {roster_name})" if roster_name else ""), actor)
        else:
            out["already"] += 1
    con.execute("UPDATE sweeps SET updated=? WHERE id=?", (now(), s["id"]))
    return out

# ---- identify ----------------------------------------------------------------------------------------------------------------------------------------

def _key(last, first):
    last = re.sub(r"[^a-z\- ]", "", SUFFIX.sub("", last.strip().lower())).strip()
    first = (re.sub(r"[^a-z ]", "", (first or "").strip().lower()).split() or [""])[0]
    return last, first

def case_record(con, last, first):
    """(state_id, entity_id) when exactly one Person in the case has this name and exactly one state ID, else None."""
    ids = store.persons_named(con, f"{first} {last}".strip())
    with_id = []
    for e in ids:
        sids = {r[0] for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field='state_id'", (e,))}
        if len(sids) == 1:
            with_id.append((sids.pop(), e))
    return with_id[0] if len(ids) == 1 and len(with_id) == 1 else None

def printed_ids(con, last, first):
    """{state_id: ev_id} for IDs printed on the same line as 'Last, First' in the case's evidence text."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_fts'").fetchone():
        return {}
    word = re.sub(r"[^A-Za-z]", " ", last).split()
    if not word:
        return {}
    q = '"' + max(word, key=len).replace('"', "") + '"'
    pat = re.compile(re.escape(last) + r"\s*,\s*" + re.escape((first or "").split()[0] if first else ""), re.I)
    out = {}
    try:
        rows = con.execute("SELECT f.ev_id, f.text_md FROM evidence_fts JOIN evidence_files f ON f.rowid=evidence_fts.rowid WHERE evidence_fts MATCH ? LIMIT 200", (q,)).fetchall()
    except Exception:
        return {}
    for ev, text in rows:
        for line in (text or "").splitlines():
            if pat.search(line):
                for sid in ID_RE.findall(line):
                    out.setdefault(sid, ev)
    return out

def resolve(con, sweep_id, search, owner=None, limit=None, actor=""):
    """Identify the sweep's pending people. search(last, first) -> [{state_id, last, first, birth_year}] from the licensing source;
    owner(state_id) -> {last, first} or None (who the source says holds an ID; used to check IDs printed in evidence).
    Returns {matched, ambiguous, no_record, errors, left}."""
    s = get(con, sweep_id)
    rows = con.execute("SELECT id,last,first FROM sweep_members WHERE sweep_id=? AND match='pending' AND match_manual=0 ORDER BY last, first", (s["id"],)).fetchall()
    out = {"matched": 0, "ambiguous": 0, "no_record": 0, "errors": [], "left": 0}
    if limit is not None:
        out["left"] = max(0, len(rows) - limit)
        rows = rows[:limit]
    for mid, last, first in rows:
        hit = case_record(con, last, first)
        if hit:
            _set(con, s["id"], mid, "matched", hit[0], "the only person in the case with this name and a state ID", actor, entity_id=hit[1])
            out["matched"] += 1
            continue
        if owner:
            good = []
            for sid, ev in printed_ids(con, last, first).items():
                try:
                    who = owner(sid)
                except Exception as e:
                    out["errors"].append(f"{last}, {first}: {e}"); who = None
                if who and _key(who.get("last", ""), "")[0] == _key(last, "")[0]:
                    good.append((sid, ev))
                elif who:
                    _event(con, s["id"], mid, "note", f"{sid} is printed next to this name in {ev}, but the source says it belongs to {who.get('last')}, {who.get('first')}: not used", actor)
            if len(good) == 1:
                _set(con, s["id"], mid, "matched", good[0][0], f"state ID printed next to the name in {good[0][1]}, and the source gives it to this surname", actor)
                out["matched"] += 1
                continue
        try:
            cands = search(last, (first or "").split()[0] if first else "")
        except Exception as e:
            out["errors"].append(f"{last}, {first}: {e}")
            continue
        k = _key(last, first)
        cands = [c for c in cands if _key(c.get("last", ""), c.get("first", "")) == k]
        if len(cands) == 1:
            _set(con, s["id"], mid, "matched", cands[0]["state_id"], "one exact name match in the source", actor)
            out["matched"] += 1
        elif cands:
            con.execute("UPDATE sweep_members SET match='ambiguous', candidates=?, updated=? WHERE id=?", (json.dumps(cands), now(), mid))
            _event(con, s["id"], mid, "ambiguous", f"{len(cands)} people in the source have this name: " + ", ".join(c["state_id"] + (f" (born {c['birth_year']})" if c.get("birth_year") else "") for c in cands), actor)
            out["ambiguous"] += 1
        else:
            con.execute("UPDATE sweep_members SET match='no_record', updated=? WHERE id=?", (now(), mid))
            _event(con, s["id"], mid, "no_record", "no one in the source has this exact name", actor)
            out["no_record"] += 1
    return out

def _set(con, sweep_id, mid, match, state_id, basis, actor, manual=0, entity_id=None):
    eid = entity_id or (store.by_identifier(con, "state_id", state_id) if state_id else None)
    con.execute("UPDATE sweep_members SET match=?, state_id=?, match_basis=?, match_manual=?, entity_id=COALESCE(?, entity_id), candidates=CASE WHEN ?='matched' THEN '' ELSE candidates END, updated=? WHERE id=?",
                (match, state_id or "", basis, manual, eid, match, now(), mid))
    _event(con, sweep_id, mid, "identified" if match == "matched" else match, (f"{state_id}: " if state_id else "") + basis, actor)

def set_match(con, member_id, state_id="", match="matched", note="", actor=""):
    """A person settles who someone is: a state ID (matched), or no_record / excluded / pending (start again). Never changed by automatic steps after."""
    r = con.execute("SELECT sweep_id FROM sweep_members WHERE id=?", (member_id,)).fetchone()
    if r is None:
        raise ValueError("no such person in the sweep")
    state_id = (state_id or "").strip().upper()
    if match == "matched" and not ID_RE.fullmatch(state_id):
        raise ValueError("a state ID is two letters and seven digits")
    if match not in MATCHES:
        raise ValueError(f"match must be one of {', '.join(MATCHES)}")
    basis = f"set by {actor or 'a person'}" + (f": {note}" if note else "")
    if match == "pending":
        con.execute("UPDATE sweep_members SET match='pending', state_id='', entity_id=NULL, match_basis='', match_manual=0, flag='', flag_detail='', updated=? WHERE id=?", (now(), member_id))
        _event(con, r[0], member_id, "note", "identity cleared to be worked out again" + (f": {note}" if note else ""), actor)
        return
    _set(con, r[0], member_id, match, state_id if match == "matched" else "", basis, actor, manual=1)

def review(con, member_id, status, note="", actor=""):
    if status not in REVIEWS:
        raise ValueError(f"review must be one of {', '.join(x for x in REVIEWS if x)}")
    r = con.execute("SELECT sweep_id FROM sweep_members WHERE id=?", (member_id,)).fetchone()
    if r is None:
        raise ValueError("no such person in the sweep")
    con.execute("UPDATE sweep_members SET review_status=?, review_note=?, updated=? WHERE id=?", (status, note or "", now(), member_id))
    _event(con, r[0], member_id, "review", f"{status or 'cleared the review'}" + (f": {note}" if note else ""), actor)

# ---- look up and assess ------------------------------------------------------------------------------------------------------------------------------

def to_look_up(con, sweep_id, connector_id="oh-educator-core"):
    """[(state_id, known facts)] for the identified people: known = facts already filed from the connector, so the next run files only what is new."""
    out = []
    for (sid,) in con.execute("SELECT DISTINCT state_id FROM sweep_members WHERE sweep_id=? AND match='matched' AND state_id!='' ORDER BY state_id", (sweep_id,)):
        eid = store.by_identifier(con, "state_id", sid)
        known = [list(r) for r in con.execute("SELECT field, value, note, record_ref FROM facts WHERE entity_id=? AND loaded_from=?", (eid, f"connector:{connector_id}"))] if eid else []
        out.append((sid, known))
    return out

_EXP = re.compile(r"expires (\d{4}-\d{2}-\d{2})")

def _facts(con, eid):
    return con.execute("SELECT field, value, note FROM facts WHERE entity_id=? AND field IN ('credential','public_discipline','license_gap')", (eid,)).fetchall()

def judge(title, facts, rule_list, today=None):
    """(flags, detail, summary) for one person from their licensing facts. Pure: tested on its own."""
    today = today or store.today()
    flags, detail, current = [], [], []
    for field, value, note in facts:
        if field == "public_discipline" and value == "yes":
            flags.append("discipline"); detail.append("public discipline shown on the state record")
        elif field == "credential":
            st = re.search(r"status ([^;]+)", note or "")
            if st and ACTION.search(st.group(1)):
                flags.append("credential_action"); detail.append(f"{value}: {st.group(1).strip()}")
                continue
            m = _EXP.search(note or "")
            if not m or m.group(1) >= today:
                current.append(value + (f" (to {m.group(1)})" if m else ""))
    gaps = sorted(v for f, v, _ in facts if f == "license_gap")
    if gaps:
        flags.append("license_gap"); detail.append("school year(s) worked with no valid credential: " + ", ".join(gaps))
    for r in rule_list:
        if re.search(r["title_pattern"], title or "", re.I):
            if not any(re.search(r["credential_pattern"], c, re.I) for c in current):
                flags.append("no_role_credential"); detail.append(f"{title}: no current credential matching {r['credential_pattern']}" + (f" ({r['note']})" if r["note"] else ""))
            break
    flags = list(dict.fromkeys(flags)) or ["ok"]
    return ",".join(flags), "; ".join(dict.fromkeys(detail)), "; ".join(current)

def assess(con, sweep_id, actor="", today=None):
    """Flag every identified person from their facts. When a person's flag changes after an earlier check, the sweep's Triage task gets a
    sub-task listing the changes. Returns {assessed, changed: [...], task}."""
    s = get(con, sweep_id)
    rl = rules(con)
    changed, n = [], 0
    for mid, last, first, title, sid, eid, old in con.execute(
            "SELECT id,last,first,title,state_id,entity_id,flag FROM sweep_members WHERE sweep_id=? AND match='matched' AND state_id!=''", (s["id"],)).fetchall():
        eid = eid or store.by_identifier(con, "state_id", sid)
        if not eid:
            continue
        facts = _facts(con, eid)
        if not facts:
            continue
        flag, detail, summary = judge(title, facts, rl, today)
        n += 1
        con.execute("UPDATE sweep_members SET entity_id=?, flag=?, flag_detail=?, summary=?, checked=?, updated=? WHERE id=?", (eid, flag, detail, summary, store.today(), now(), mid))
        if flag != old:
            _event(con, s["id"], mid, "flag", f"{old or 'not assessed'} -> {flag}" + (f": {detail}" if detail else ""), actor)
            if old:
                changed.append(f"{last}, {first} ({sid}): {old} -> {flag}" + (f": {detail}" if detail else ""))
    task = None
    if changed and s["action_id"]:
        task = _change_task(con, s, changed, actor)
    con.execute("UPDATE sweeps SET checked=?, updated=? WHERE id=?", (now(), now(), s["id"]))
    return {"assessed": n, "changed": changed, "task": task}

def _change_task(con, s, changed, actor):
    base = f"SWEEP-{s['name']}-"
    n = 1 + max([int(r[0][len(base):]) for r in con.execute("SELECT ref FROM actions WHERE ref LIKE ?", (base + "%",)) if r[0][len(base):].isdigit()] or [0])
    aid = store.new_id()
    body = "\n".join(f"- {c}" for c in changed[:200]) + (f"\n- and {len(changed) - 200} more" if len(changed) > 200 else "")
    con.execute("""INSERT INTO actions(id,ref,kind,title,sent_date,status,status_text,status_basis,next_step,updated,loaded_from,ai_class,ai_class_basis,parent_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (aid, f"{base}{n}", "follow_up", f"Sweep {s['title']}: {len(changed)} change{'s' if len(changed) != 1 else ''} in the public record ({store.today()})",
                 store.today(), "new", "Changes found by a re-check", "manual", "Read each person's record on Workflows > Sweeps and record a review.\n\n" + body,
                 store.today(), "sweeps", "human", "manual", s["action_id"]))
    triage.log(con, aid, f"Opened by the re-check of sweep {s['name']}", actor)
    triage.log(con, s["action_id"], f"Sub-task added: {base}{n}", actor)
    return f"{base}{n}"

# ---- export and import -------------------------------------------------------------------------------------------------------------------------------

EXPORT_COLS = ["last", "first", "title", "location", "match", "state_id", "match_basis", "flag", "flag_detail", "summary", "review_status", "review_note", "checked"]

def export_csv(con, sweep_id):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for r in con.execute(f"SELECT {','.join(EXPORT_COLS)} FROM sweep_members WHERE sweep_id=? ORDER BY last, first", (sweep_id,)):
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()

_LEGACY_MATCH = [(re.compile(r"^(PROBABLE )?MATCH", re.I), "matched"), (re.compile(r"AMBIG", re.I), "ambiguous"),
                 (re.compile(r"\bNO\b.*RECORD|NOT FOUND|WITHOUT PUBLIC (STATE )?ID", re.I), "no_record")]     # a probable match keeps its wording in match_basis

def import_results(con, sweep_id, data, actor=""):
    """Load a sweep's earlier results from a CSV (columns name or last/first, title or positions, location, match, state_id, flag, review_status,
    review_note; other columns are kept in extra). Rows already in the sweep are updated. Returns {added, updated}."""
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    rd = csv.DictReader(io.StringIO(text))
    out = {"added": 0, "updated": 0}
    known = {"name", "last", "first", "title", "positions", "location", "match", "state_id", "review_status", "review_note", "current_credentials", "current_license"}
    for r in rd:
        last, first = (r.get("last", ""), r.get("first", "")) if r.get("last") else split_name(r.get("name", ""))
        if not last:
            continue
        title = r.get("title") or r.get("positions") or ""
        loc = r.get("location") or ""
        m = next((v for rx, v in _LEGACY_MATCH if rx.search(r.get("match") or "")), "pending")
        sid = (r.get("state_id") or "").strip().upper()
        if m == "matched" and not ID_RE.fullmatch(sid):
            m = "pending"
        extra = {k: v for k, v in r.items() if k and k not in known and (v or "").strip()}
        rv = (r.get("review_status") or "").strip().lower()
        note = (r.get("review_note") or "").strip()
        if rv not in REVIEWS:                                    # a wording this page does not use: kept in the note, the person is left open for review
            note = f"{r['review_status'].strip()}: {note}" if note else r["review_status"].strip()
            rv = "open"
        row = con.execute("SELECT id FROM sweep_members WHERE sweep_id=? AND last=? AND first=? AND title=? AND location=?", (sweep_id, last, first, title, loc)).fetchone()
        basis = "imported: " + (r.get("match") or "").strip()
        eid = store.by_identifier(con, "state_id", sid) if sid else None
        summ = r.get("current_credentials") or r.get("current_license") or ""
        if row:
            con.execute("""UPDATE sweep_members SET match=?, state_id=?, match_basis=?, entity_id=COALESCE(?,entity_id), summary=?, review_status=?, review_note=?, extra=?, updated=? WHERE id=?""",
                        (m, sid if m == "matched" else "", basis, eid, summ, rv, note, json.dumps(extra, sort_keys=True) if extra else "", now(), row[0]))
            out["updated"] += 1
            mid = row[0]
        else:
            mid = store.new_id()
            con.execute("""INSERT INTO sweep_members(id,sweep_id,last,first,title,location,entity_id,state_id,match,match_basis,summary,review_status,review_note,extra,updated)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (mid, sweep_id, last, first, title, loc, eid, sid if m == "matched" else "", m, basis, summ, rv, note, json.dumps(extra, sort_keys=True) if extra else "", now()))
            out["added"] += 1
        _event(con, sweep_id, mid, "note", f"imported from an earlier sweep file: match {r.get('match') or '?'}" + (f", flag {r['flag']}" if r.get("flag") else ""), actor)
    return out

def log_entry(con, sweep_id, last, first, text, actor="", at=""):
    """Attach an earlier identity-resolution note to the person it is about (by name). Returns True when a person was found."""
    r = con.execute("SELECT id FROM sweep_members WHERE sweep_id=? AND lower(last)=lower(?) AND lower(first)=lower(?)", (sweep_id, last, first)).fetchone()
    if r is None:
        return False
    con.execute("INSERT INTO sweep_events(sweep_id,member_id,at,kind,text,actor) VALUES (?,?,?,?,?,?)", (sweep_id, r[0], at or now(), "identified", text[:2000], actor))
    return True
