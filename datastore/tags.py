"""Tags on entities: definitions, rules that apply them, and manual tagging. Standard library only (rules are read from YAML by the caller).

A tag rule is a small declarative object. Clauses are combined with any / all / none:

    id: revoked
    label: License revoked
    important: true
    color: bad
    any:
      - fact: {field: [issue, detail], matches: '\\brevo(ked|cation)\\b', not_matches: '\\b(no|not|may|intends?)\\b[^.;]{0,25}\\brevo'}
    none:
      - type: Address

Clause kinds: fact (field, equals, matches, not_matches, min), finding (category, status, matches, not_matches: its words; without a status only open and
supported findings count, so a tip or a retracted one never tags anybody), type, link (kind, status), tag (another tag), has (photo | alias | social | link).
Rules only ever add or remove tags with source "rule"; tags a person added (manual) or removed (suppressed) are never changed by a run.
"""
import json
import re
from . import store

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
COLORS = ("", "accent", "good", "warn", "bad", "info")
HAS = ("photo", "alias", "social", "link")
CLAUSES = ("fact", "finding", "type", "link", "tag", "has")

class RuleError(ValueError):
    pass

def _rx(p, what):
    try:
        return re.compile(p, re.I)
    except re.error as e:
        raise RuleError(f"{what}: bad pattern ({e})")

def validate(rule):
    """Check a rule object and return it cleaned. Raises RuleError with a message that says what is wrong."""
    if not isinstance(rule, dict):
        raise RuleError("a tag is a mapping with an id and a label")
    tid = str(rule.get("id", "")).strip()
    if not SLUG.match(tid):
        raise RuleError(f"tag id {tid!r}: use lowercase letters, digits and hyphens (up to 41 characters)")
    label = str(rule.get("label") or tid).strip()[:60]
    color = str(rule.get("color", "") or "")
    if color not in COLORS:
        raise RuleError(f"{tid}: color must be one of {', '.join(c for c in COLORS if c)}")
    out = {"id": tid, "label": label, "description": str(rule.get("description", ""))[:300], "important": bool(rule.get("important")), "color": color}
    for grp in ("any", "all", "none"):
        items = rule.get(grp)
        if items is None:
            continue
        if not isinstance(items, list):
            raise RuleError(f"{tid}.{grp}: expected a list of clauses")
        out[grp] = [_clause(tid, c) for c in items]
    if not any(out.get(g) for g in ("any", "all")):
        out["manual_only"] = True
    return out

def _clause(tid, c):
    if not isinstance(c, dict) or len(c) != 1 or next(iter(c)) not in CLAUSES:
        raise RuleError(f"{tid}: each clause has exactly one of {', '.join(CLAUSES)}")
    (kind, spec), = c.items()
    if kind == "fact":
        if not isinstance(spec, dict) or not spec.get("field"):
            raise RuleError(f"{tid}: fact needs a field")
        fields = spec["field"] if isinstance(spec["field"], list) else [spec["field"]]
        spec = {"field": [str(f) for f in fields], **{k: spec[k] for k in ("equals", "matches", "not_matches", "min") if k in spec}}
        for k in ("matches", "not_matches"):
            if k in spec:
                _rx(str(spec[k]), f"{tid}.fact.{k}")
        spec["min"] = max(1, int(spec.get("min", 1)))
    elif kind == "finding":
        from .findings import STATUSES
        spec = spec if isinstance(spec, dict) else {}
        lst = lambda v: [str(x) for x in (v if isinstance(v, list) else [v])]
        out = {"status": lst(spec.get("status") or ["open", "supported"])}
        if set(out["status"]) - set(STATUSES):
            raise RuleError(f"{tid}: finding status must be among {', '.join(STATUSES)}")
        if spec.get("category"):
            out["category"] = lst(spec["category"])
        for k in ("matches", "not_matches"):
            if k in spec:
                _rx(str(spec[k]), f"{tid}.finding.{k}"); out[k] = str(spec[k])
        spec = out
    elif kind == "type":
        if spec not in ("Person", "Business", "Address", "Social"):
            raise RuleError(f"{tid}: type must be Person, Business, Address or Social")
    elif kind == "link":
        spec = spec if isinstance(spec, dict) else {}
        if "to" in spec:
            to = spec["to"] if isinstance(spec["to"], list) else [spec["to"]]
            spec = {**spec, "to": [str(x).strip() for x in to if str(x).strip()]}
            if not spec["to"]:
                raise RuleError(f"{tid}: link to needs an entity name")
        if spec.get("status") not in (None, "confirmed", "self_reported", "unverified", "rumored"):
            raise RuleError(f"{tid}: link status must be confirmed, self_reported, unverified or rumored")
    elif kind == "tag":
        if not SLUG.match(str(spec)):
            raise RuleError(f"{tid}: tag clause needs another tag's id")
    elif kind == "has" and spec not in HAS:
        raise RuleError(f"{tid}: has must be one of {', '.join(HAS)}")
    return {kind: spec}

def _regexp(pattern, value):
    try:
        return 1 if value is not None and re.search(pattern, str(value), re.I) else 0
    except re.error:
        return 0

def _findings(con, spec, eid=None):
    """(entity id, ref, issue, evidence) of the findings a finding clause selects, for one entity or all."""
    q, a = f"SELECT entity_id, ref, issue, source_evidence FROM findings WHERE entity_id IS NOT NULL AND status IN ({','.join('?' * len(spec['status']))})", list(spec["status"])
    if eid:
        q += " AND entity_id=?"; a.append(eid)
    if spec.get("category"):
        q += f" AND category IN ({','.join('?' * len(spec['category']))})"; a += spec["category"]
    return [r for r in con.execute(q + " ORDER BY ref", a).fetchall() if ("matches" not in spec or _regexp(spec["matches"], r[2])) and not ("not_matches" in spec and _regexp(spec["not_matches"], r[2]))]

def _ids(con, clause, applied):
    (kind, spec), = clause.items()
    if kind == "finding":
        return {r[0] for r in _findings(con, spec)}
    if kind == "type":
        return {r[0] for r in con.execute("SELECT id FROM entities WHERE type=?", (spec,))}
    if kind == "has":
        sql = {"photo": "SELECT DISTINCT entity_id FROM entity_photos",
               "alias": "SELECT DISTINCT entity_id FROM entity_aliases",
               "social": "SELECT DISTINCT b_entity_id FROM links WHERE kind='account of'",
               "link": "SELECT a_entity_id FROM links UNION SELECT b_entity_id FROM links"}[spec]
        try:
            return {r[0] for r in con.execute(sql)}
        except Exception:
            return set()                                   # the table does not exist yet in an older database
    if kind == "link":
        q, a = "SELECT a_entity_id, b_entity_id FROM links WHERE 1=1", []
        if spec.get("kind"):
            q += " AND kind=?"; a.append(spec["kind"])
        if spec.get("status"):
            q += " AND status=?"; a.append(spec["status"])
        if spec.get("to"):                                   # only the entities that link TO the named entity (by name, alias or id)
            from . import employment
            targets = {t for n in spec["to"] for t in ([n] if con.execute("SELECT 1 FROM entities WHERE id=?", (n,)).fetchone() else [employment.find_org(con, n)]) if t}
            if not targets:
                return set()
            q += f" AND b_entity_id IN ({','.join('?' * len(targets))})"; a += sorted(targets)
            return {r[0] for r in con.execute(q, a)}
        return {x for r in con.execute(q, a) for x in r}
    if kind == "tag":
        return set(applied.get(spec, ()))
    marks = ",".join("?" * len(spec["field"]))
    q, a = f"SELECT entity_id FROM facts WHERE field IN ({marks})", list(spec["field"])
    if "equals" in spec:
        q += " AND lower(value)=lower(?)"; a.append(str(spec["equals"]))
    if "matches" in spec:
        q += " AND regexp(?, value)"; a.append(str(spec["matches"]))
    if "not_matches" in spec:
        q += " AND NOT regexp(?, value)"; a.append(str(spec["not_matches"]))
    q += " GROUP BY entity_id HAVING COUNT(*)>=?"; a.append(spec["min"])
    return {r[0] for r in con.execute(q, a)}

def matching(con, rule, applied):
    """The set of entity ids a validated rule selects. `applied` maps tag ids already computed this run (for tag clauses)."""
    con.create_function("regexp", 2, _regexp)
    result = None
    if rule.get("any"):
        result = set().union(*(_ids(con, c, applied) for c in rule["any"]))
    for c in rule.get("all", []):
        s = _ids(con, c, applied)
        result = s if result is None else result & s
    if result is None:
        return set()
    for c in rule.get("none", []):
        result -= _ids(con, c, applied)
    return result

def _snip(value, pattern=None, room=70):
    """The words of a fact worth quoting: around the regex match when there is one, else the start."""
    v = " ".join(str(value or "").split())
    m = None
    if pattern:
        try:
            m = re.search(pattern, v, re.I)
        except re.error:
            m = None
    if m and len(v) > room * 2:
        a, b = max(0, m.start() - room), min(len(v), m.end() + room)
        return ("…" if a else "") + v[a:b].strip() + ("…" if b < len(v) else "")
    return v[:room * 2] + ("…" if len(v) > room * 2 else "")

def _clause_reason(con, clause, eid, applied, labels):
    """Why `eid` satisfies one clause, in words, or None when it does not."""
    (kind, spec), = clause.items()
    if kind == "finding":
        rows = _findings(con, spec, eid)
        return f"{rows[0][1]}: “{_snip(rows[0][2], spec.get('matches'))}”" + (f" ({rows[0][3]})" if rows[0][3] else "") + (f" (and {len(rows) - 1} more)" if len(rows) > 1 else "") if rows else None
    if kind == "type":
        r = con.execute("SELECT 1 FROM entities WHERE id=? AND type=?", (eid, spec)).fetchone()
        return f"is a {spec}" if r else None
    if kind == "tag":
        return f"is tagged {labels.get(spec, spec)}" if eid in applied.get(spec, ()) else None
    if kind == "has":
        if spec == "social":
            r = con.execute("SELECT e.name FROM links l JOIN entities e ON e.id=l.a_entity_id WHERE l.b_entity_id=? AND l.kind='account of' LIMIT 1", (eid,)).fetchone()
            return f"owns the account {r[0]}" if r else None
        if eid in _ids(con, clause, applied):
            return {"photo": "has a photo", "alias": "has an alias", "link": "has a connection"}.get(spec, f"has {spec}")
        return None
    if kind == "link":
        q, a = ("SELECT l.kind, e.name, l.source_evidence FROM links l JOIN entities e ON e.id=l.b_entity_id WHERE l.a_entity_id=?", [eid])
        if spec.get("kind"):
            q += " AND l.kind=?"; a.append(spec["kind"])
        if spec.get("status"):
            q += " AND l.status=?"; a.append(spec["status"])
        rows = con.execute(q, a).fetchall()
        if spec.get("to"):
            from . import employment
            targets = {t for n in spec["to"] for t in ([n] if con.execute("SELECT 1 FROM entities WHERE id=?", (n,)).fetchone() else [employment.find_org(con, n)]) if t}
            names = {r[0] for t in targets for r in con.execute("SELECT name FROM entities WHERE id=?", (t,))}
            rows = [r for r in rows if r[1] in names]
        if not rows:
            return None
        k, n, ev = rows[0]
        return f"{k} {n}" + (f" ({ev})" if ev else "")
    q, a = f"SELECT field, value, source_evidence FROM facts WHERE entity_id=? AND field IN ({','.join('?' * len(spec['field']))})", [eid, *spec["field"]]
    rows = []
    for f, v, ev in con.execute(q, a):
        if "equals" in spec and str(v or "").lower() != str(spec["equals"]).lower():
            continue
        if "matches" in spec and not _regexp(spec["matches"], v):
            continue
        if "not_matches" in spec and _regexp(spec["not_matches"], v):
            continue
        rows.append((f, v, ev))
    if len(rows) < spec.get("min", 1):
        return None
    f, v, ev = rows[0]
    more = f" (and {len(rows) - 1} more)" if len(rows) > 1 else ""
    if "equals" in spec:
        return f"{f} is “{v}”" + (f" ({ev})" if ev else "") + more
    return f"{f.replace('_', ' ')}: “{_snip(v, spec.get('matches'))}”" + (f" ({ev})" if ev else "") + more

def explain(con, rule, eid, applied, labels=None):
    """Why a rule tag applies to one record, in words: the facts, links or accounts that matched, with their evidence (stored as the basis)."""
    labels = labels or {}
    bits = []
    for c in rule.get("any", []):
        r = _clause_reason(con, c, eid, applied, labels)
        if r:
            bits.append(r); break
    for c in rule.get("all", []):
        r = _clause_reason(con, c, eid, applied, labels)
        if r:
            bits.append(r)
    return ("; ".join(bits) or describe(rule))[:400]

def describe(rule):
    """One line saying why a rule tag was applied (stored as the basis)."""
    def one(c):
        (k, s), = c.items()
        if k == "fact":
            fields = "/".join(x.replace("_", " ") for x in s["field"])
            bits = [f"an {fields} fact" if fields[:1] in "aeiou" else f"a {fields} fact"]
            for key, word in (("equals", "equal to"), ("matches", "matching the pattern"), ("not_matches", "and not the pattern")):
                if key in s:
                    bits.append(f"{word} {s[key]}" if key != "equals" else f"{word} “{s[key]}”")
            return " ".join(bits)
        return f"{k} {s}" if not isinstance(s, dict) else f"{k} " + ", ".join(f"{a}={b}" for a, b in s.items())
    parts = [("any of: " if len(rule[g]) > 1 and g == "any" else "") + "; ".join(one(c) for c in rule[g]) for g in ("any", "all") if rule.get(g)]
    return ("rule: " + " and ".join(parts) + ("; excluding " + "; ".join(one(c) for c in rule["none"]) if rule.get("none") else ""))[:400]

def load_rules(case_dir):
    """The raw rules from <case>/config/tags.yaml, or None when the file does not exist (then config tags are left as they are)."""
    from pathlib import Path
    import yaml
    p = Path(case_dir) / "config" / "tags.yaml"
    if not p.exists():
        return None
    return (yaml.safe_load(p.read_text()) or {}).get("tags") or []

def sync_config(con, rules):
    """Make the config tags match `rules` (a list of raw rule mappings). Returns (cleaned rules in order, problems)."""
    cleaned, problems, seen = [], [], set()
    for raw in rules or []:
        try:
            r = validate(raw)
        except RuleError as e:
            problems.append(str(e)); continue
        if r["id"] in seen:
            problems.append(f"{r['id']}: defined twice"); continue
        seen.add(r["id"]); cleaned.append(r)
    for i, r in enumerate(cleaned):
        con.execute("""INSERT INTO tag_defs(id,label,description,important,color,source,rule_json,position,created) VALUES (?,?,?,?,?,'config',?,?,?)
                       ON CONFLICT(id) DO UPDATE SET label=excluded.label, description=excluded.description, important=excluded.important, color=excluded.color,
                                                     source='config', rule_json=excluded.rule_json, position=excluded.position""",
                    (r["id"], r["label"], r["description"], int(r["important"]), r["color"], json.dumps(r), i, store.today()))
    for tid, label, desc, imp, color in con.execute("SELECT tag_id, label, description, important, color FROM tag_overrides").fetchall():
        con.execute("UPDATE tag_defs SET label=?, description=?, important=?, color=? WHERE id=? AND source='config'", (label, desc, imp, color, tid))     # a person's edits win over the file's display fields
    gone = [x[0] for x in con.execute("SELECT id FROM tag_defs WHERE source='config'") if x[0] not in seen]
    for t in gone:                                                      # removed from the file: drop its computed tags, keep nothing a person typed
        con.execute("DELETE FROM entity_tags WHERE tag_id=? AND source IN ('rule','suppressed')", (t,))
        if con.execute("SELECT 1 FROM entity_tags WHERE tag_id=?", (t,)).fetchone():
            con.execute("UPDATE tag_defs SET source='manual', rule_json='' WHERE id=?", (t,))     # people tagged with it by hand: it lives on as a manual tag
        else:
            con.execute("DELETE FROM tag_defs WHERE id=?", (t,))
    return cleaned, problems

def set_display(con, tag_id, label, description="", important=False, color=""):
    """Change how a config tag is shown (not what it matches; that stays in config/tags.yaml). Remembered across syncs."""
    if color not in COLORS:
        raise ValueError("unknown color")
    label = " ".join(str(label or "").split())[:60]
    if not label:
        raise ValueError("a tag needs a name")
    con.execute("INSERT INTO tag_overrides(tag_id,label,description,important,color) VALUES (?,?,?,?,?) ON CONFLICT(tag_id) DO UPDATE SET label=excluded.label,description=excluded.description,important=excluded.important,color=excluded.color",
                (tag_id, label, str(description)[:300], int(bool(important)), color))
    con.execute("UPDATE tag_defs SET label=?, description=?, important=?, color=? WHERE id=?", (label, str(description)[:300], int(bool(important)), color, tag_id))

def reset_display(con, tag_id):
    """Drop a person's edits to a config tag and go back to what config/tags.yaml says."""
    con.execute("DELETE FROM tag_overrides WHERE tag_id=?", (tag_id,))
    r = con.execute("SELECT rule_json FROM tag_defs WHERE id=?", (tag_id,)).fetchone()
    rule = json.loads(r[0]) if r and r[0] else None
    if rule:
        con.execute("UPDATE tag_defs SET label=?, description=?, important=?, color=? WHERE id=?", (rule["label"], rule["description"], int(rule["important"]), rule["color"], tag_id))

def apply(con, rules=None):
    """Recompute every rule tag. `rules` (raw mappings from config/tags.yaml) are synced first when given. Returns a summary dict. Caller commits."""
    problems = []
    if rules is not None:
        _, problems = sync_config(con, rules)
    defs = [(r[0], json.loads(r[1])) for r in con.execute("SELECT id, rule_json FROM tag_defs WHERE source='config' AND rule_json!='' ORDER BY position")]
    applied, summary = {}, {}
    labels = dict(con.execute("SELECT id, label FROM tag_defs"))
    for tid, rule in defs:
        ids = matching(con, rule, applied)
        applied[tid] = ids
        keep = {r[0]: r[1] for r in con.execute("SELECT entity_id, source FROM entity_tags WHERE tag_id=?", (tid,))}
        want = {e for e in ids if keep.get(e) not in ("manual", "suppressed")}
        had = {r[0]: r[1] for r in con.execute("SELECT entity_id, basis FROM entity_tags WHERE tag_id=? AND source='rule'", (tid,))}
        added = 0
        for e in want:                                                  # the basis says what matched, and is refreshed when the facts behind it change
            why = explain(con, rule, e, applied, labels)
            if e not in had:
                con.execute("INSERT OR REPLACE INTO entity_tags(entity_id,tag_id,source,basis,created) VALUES (?,?,'rule',?,?)", (e, tid, why, store.today())); added += 1
            elif had[e] != why:
                con.execute("UPDATE entity_tags SET basis=? WHERE entity_id=? AND tag_id=? AND source='rule'", (why, e, tid))
        removed = [e for e, s in keep.items() if s == "rule" and e not in want]
        for e in removed:
            con.execute("DELETE FROM entity_tags WHERE entity_id=? AND tag_id=? AND source='rule'", (e, tid))
        summary[tid] = {"entities": len(ids), "added": added, "removed": len(removed)}
    return {"tags": summary, "problems": problems}

def add_manual(con, entity_id, tag_id, basis=""):
    if con.execute("SELECT 1 FROM tag_defs WHERE id=?", (tag_id,)).fetchone() is None:
        raise ValueError("no such tag")
    if con.execute("SELECT 1 FROM entities WHERE id=?", (entity_id,)).fetchone() is None:
        raise LookupError("no such entity")
    con.execute("INSERT OR REPLACE INTO entity_tags(entity_id,tag_id,source,basis,created) VALUES (?,?,'manual',?,?)", (entity_id, tag_id, basis[:300], store.today()))

def remove(con, entity_id, tag_id):
    """Remove a tag. A rule tag becomes suppressed so the next run does not put it back; a manual tag is deleted."""
    r = con.execute("SELECT source FROM entity_tags WHERE entity_id=? AND tag_id=?", (entity_id, tag_id)).fetchone()
    if r is None:
        return
    if r[0] == "rule":
        con.execute("UPDATE entity_tags SET source='suppressed', basis='removed by hand' WHERE entity_id=? AND tag_id=?", (entity_id, tag_id))
    else:
        con.execute("DELETE FROM entity_tags WHERE entity_id=? AND tag_id=?", (entity_id, tag_id))

def create_manual(con, tag_id, label, description="", important=False, color=""):
    if not SLUG.match(tag_id or ""):
        raise ValueError("tag id: lowercase letters, digits and hyphens")
    if color not in COLORS:
        raise ValueError("unknown color")
    if con.execute("SELECT 1 FROM tag_defs WHERE id=?", (tag_id,)).fetchone():
        raise ValueError("that tag already exists")
    con.execute("INSERT INTO tag_defs(id,label,description,important,color,source,position,created) VALUES (?,?,?,?,?, 'manual', 1000, ?)",
                (tag_id, (label or tag_id)[:60], description[:300], int(bool(important)), color, store.today()))

def of_entities(con, ids):
    """{entity_id: [tag dicts]} for the given ids, important tags first."""
    out = {i: [] for i in ids}
    if not ids:
        return out
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        rows = con.execute(f"""SELECT t.entity_id, d.id, d.label, d.important, d.color, t.source, t.basis FROM entity_tags t JOIN tag_defs d ON d.id=t.tag_id
                               WHERE t.entity_id IN ({','.join('?' * len(part))}) AND t.source!='suppressed' ORDER BY d.important DESC, d.position, d.label""", part)
        for e, i_, lab, imp, col, src, basis in rows:
            out[e].append({"id": i_, "label": lab, "important": bool(imp), "color": col, "source": src, "basis": basis})
    return out
