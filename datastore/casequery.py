"""Read-only questions about a case: full-text search of the evidence, one record with everything the case holds on it, records by the entity query language,
an evidence item's text a page at a time, chains of connections between two records, and the case's handling rules. Used by tools/case_query.py, which the
AI pass may run, and by aiqueue.context. Opens nothing for writing; full dates of birth are left out (birth years are given); withheld words are replaced by scrub()."""
import re, sqlite3
from collections import deque
from pathlib import Path

NO_FIELDS = ("birth_date",)          # the full date is protected; a birth year is ordinary and tells same-name people apart
EV = re.compile(r"EV-\d{4}")

def connect(case):
    db = Path(case) / "datastore" / "case.db"
    if not db.exists():
        raise FileNotFoundError(f"no case database at {db}")
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)

def _q(con, sql, args=()):
    """Rows readable by column name, without changing the connection the caller passed in."""
    cur = con.cursor(); cur.row_factory = sqlite3.Row
    return cur.execute(sql, args)

def withheld(con):
    try:
        return [r[0] for r in _q(con, "SELECT target_id FROM case_rules WHERE kind='withhold_term' AND active=1") if r[0]]
    except sqlite3.OperationalError:
        return []

def scrub(obj, terms):
    if not terms:
        return obj
    rx = re.compile("|".join(re.escape(t) for t in terms), re.I)
    def s(x):
        if isinstance(x, str):
            return rx.sub("[withheld]", x)
        if isinstance(x, list):
            return [s(y) for y in x]
        if isinstance(x, dict):
            return {k: s(v) for k, v in x.items()}
        return x
    return s(obj)

def resolve(con, ref):
    """[(id, name, type)] for an id, an exact name or alias (ignoring case), else names and aliases containing it."""
    ref = (ref or "").strip()
    r = _q(con, "SELECT id, name, type FROM entities WHERE id=?", (ref,)).fetchone()
    if r:
        return [tuple(r)]
    q = """SELECT DISTINCT e.id, e.name, e.type FROM entities e LEFT JOIN entity_aliases a ON a.entity_id=e.id
           WHERE lower(e.name)=lower(?) OR lower(a.alias)=lower(?) ORDER BY e.name LIMIT 20"""
    rows = _q(con, q, (ref, ref)).fetchall()
    if rows:
        return [tuple(x) for x in rows]
    q = """SELECT DISTINCT e.id, e.name, e.type FROM entities e LEFT JOIN entity_aliases a ON a.entity_id=e.id
           WHERE e.name LIKE ? OR a.alias LIKE ? ORDER BY length(e.name), e.name LIMIT 25"""
    return [tuple(x) for x in _q(con, q, (f"%{ref}%", f"%{ref}%")).fetchall()]

def fts_query(words):
    toks = re.findall(r"[\w'-]+", words)
    return " ".join('"' + t.replace('"', '') + '"' for t in toks)

def search(con, words, limit=30):
    out = {"query": words, "evidence": [], "records": [], "facts": []}
    q = fts_query(words)
    if q:
        try:
            for r in _q(con, """SELECT f.ev_id, f.path, snippet(evidence_fts, 0, '[', ']', ' … ', 24) AS snip FROM evidence_fts
                                    JOIN evidence_files f ON f.rowid=evidence_fts.rowid WHERE evidence_fts MATCH ? ORDER BY rank LIMIT ?""", (q, limit)):
                t = _q(con, "SELECT title FROM evidence WHERE ev_id=?", (r["ev_id"],)).fetchone()
                out["evidence"].append({"ev_id": r["ev_id"], "title": (t[0] if t else "")[:150], "file": r["path"].split("/")[-1], "snippet": r["snip"]})
        except sqlite3.OperationalError as e:
            out["evidence_error"] = str(e)
    like = f"%{words.strip()}%"
    for r in _q(con, """SELECT DISTINCT e.id, e.name, e.type FROM entities e LEFT JOIN entity_aliases a ON a.entity_id=e.id
                            WHERE e.name LIKE ? OR a.alias LIKE ? ORDER BY length(e.name) LIMIT ?""", (like, like, limit)):
        out["records"].append({"id": r["id"], "name": r["name"], "type": r["type"]})
    for r in _q(con, f"""SELECT e.name, f.field, substr(f.value,1,200) v, f.date, f.source_evidence FROM facts f JOIN entities e ON e.id=f.entity_id
                            WHERE (f.value LIKE ? OR f.note LIKE ?) AND f.field NOT IN ({','.join('?' * len(NO_FIELDS))}) LIMIT ?""", (like, like) + NO_FIELDS + (limit,)):
        out["facts"].append({"record": r["name"], "field": r["field"], "value": r["v"], "date": r["date"], "evidence": r["source_evidence"]})
    return out

def entity(con, ref, fact_cap=300):
    hits = resolve(con, ref)
    if len(hits) != 1:
        return {"query": ref, "matches": [{"id": i, "name": n, "type": t} for i, n, t in hits], "note": "several records match: ask again with an id" if hits else "no record matches"}
    eid, name, typ = hits[0]
    e = _q(con, "SELECT description, source_evidence FROM entities WHERE id=?", (eid,)).fetchone()
    facts = [dict(r) for r in _q(con, f"""SELECT f.field, substr(f.value,1,300) AS value, substr(f.note,1,200) AS note, f.date, f.date_end, f.source_evidence AS evidence, f.tier, r.name AS related
        FROM facts f LEFT JOIN entities r ON r.id=f.related_entity_id WHERE f.entity_id=? AND f.field NOT IN ({','.join('?' * len(NO_FIELDS))})
        ORDER BY f.field, COALESCE(f.date,'') DESC LIMIT ?""", (eid,) + NO_FIELDS + (fact_cap,))]
    total = _q(con, "SELECT COUNT(*) FROM facts WHERE entity_id=?", (eid,)).fetchone()[0]
    links = [dict(r) for r in _q(con, """SELECT l.kind, l.status, substr(l.basis,1,300) AS basis, o.id AS other_id, o.name AS other, o.type AS other_type,
        CASE WHEN l.a_entity_id=? THEN 'out' ELSE 'in' END AS direction, l.source_evidence AS evidence
        FROM links l JOIN entities o ON o.id=CASE WHEN l.a_entity_id=? THEN l.b_entity_id ELSE l.a_entity_id END
        WHERE l.a_entity_id=? OR l.b_entity_id=? ORDER BY l.status, o.name LIMIT 300""", (eid,) * 4)]
    findings = [dict(r) for r in _q(con, "SELECT category, status, substr(issue,1,400) AS issue, source_evidence AS evidence FROM findings WHERE entity_id=? LIMIT 60", (eid,))]
    claims = [dict(r) for r in _q(con, "SELECT ref, substr(claim,1,300) AS claim, status, source_evidence AS evidence FROM claims WHERE subject_entity_id=? LIMIT 60", (eid,))]
    tasks = [dict(r) for r in _q(con, "SELECT ref, substr(title,1,200) AS title, status FROM actions WHERE subject_entity_id=? AND status NOT IN ('complete') LIMIT 40", (eid,))]
    cited = sorted(set(EV.findall(" ".join([e["source_evidence"] or ""] + [f["evidence"] or "" for f in facts] + [l["evidence"] or "" for l in links]))))
    ev = [dict(r) for r in _q(con, f"SELECT ev_id, substr(title,1,150) AS title, collected FROM evidence WHERE ev_id IN ({','.join('?' * len(cited))}) ORDER BY ev_id LIMIT 120", cited)] if cited else []
    rules = [dict(r) for r in _q(con, "SELECT kind, label, substr(note,1,300) AS note FROM case_rules WHERE active=1 AND target_id=?", (eid,))]
    lrules = {r["target_id"]: f"{r['kind']}: {r['label']}" for r in _q(con, "SELECT target_id, kind, label FROM case_rules WHERE active=1 AND target_type='link'")}
    for l, (lid,) in zip(links, _q(con, """SELECT l.id FROM links l JOIN entities o ON o.id=CASE WHEN l.a_entity_id=? THEN l.b_entity_id ELSE l.a_entity_id END
        WHERE l.a_entity_id=? OR l.b_entity_id=? ORDER BY l.status, o.name LIMIT 300""", (eid,) * 3).fetchall()):
        if lid in lrules:
            l["case_rule"] = lrules[lid]
    return {"id": eid, "name": name, "type": typ, "description": (e["description"] or "")[:3000],
            "aliases": [r[0] for r in _q(con, "SELECT alias FROM entity_aliases WHERE entity_id=? LIMIT 40", (eid,))],
            "tags": [r[0] for r in _q(con, "SELECT tag_id FROM entity_tags WHERE entity_id=? AND source!='suppressed'", (eid,))],
            "case_rules": rules, "deceased": any(f["field"] == "date_of_death" for f in facts),
            "facts": facts, "facts_shown": f"{len(facts)} of {total}", "connections": links, "findings": findings, "claims": claims, "open_tasks": tasks, "evidence_citing": ev}

def find(con, text, limit=60):
    from . import query
    try:
        where, args = query.compile(text)
    except query.QueryError as e:
        return {"error": f"query: {e.msg}", "position": e.pos}
    rows = _q(con, f"SELECT e.id, e.name, e.type FROM entities e WHERE {where or '1'} ORDER BY e.name LIMIT ?", list(args) + [limit]).fetchall()
    return {"query": text, "records": [dict(r) for r in rows]}

def evidence(con, ev, offset=0, limit=40000):
    r = _q(con, "SELECT ev_id, title, type, tier, source_location, collected, content_md, folder FROM evidence WHERE ev_id=?", (ev.upper(),)).fetchone()
    if r is None:
        return {"error": f"no evidence item {ev}"}
    cols = {x[1] for x in _q(con, "PRAGMA table_info(evidence)")}
    reviewed = _q(con, "SELECT ai_reviewed FROM evidence WHERE ev_id=?", (r["ev_id"],)).fetchone()[0] if "ai_reviewed" in cols else None
    parts = [(x["path"].split("/")[-1], x["text_md"]) for x in _q(con, 
        "SELECT path, text_md FROM evidence_files WHERE ev_id=? AND role IN ('text','original') AND COALESCE(text_md,'')!='' ORDER BY role DESC, path", (r["ev_id"],))]
    text = "\n".join(f"===== {n} =====\n{t}" for n, t in parts)
    rules = [dict(x) for x in _q(con, "SELECT kind, label FROM case_rules WHERE active=1 AND target_type='evidence' AND target_id=?", (r["ev_id"],))]
    return {"ev_id": r["ev_id"], "title": r["title"], "type": r["type"], "tier": r["tier"], "source": r["source_location"], "collected": r["collected"],
            "ai_reviewed": reviewed, "case_rules": rules, "summary": r["content_md"][:6000], "files": [n for n, _ in parts],
            "text_chars": len(text), "offset": offset, "text": text[offset:offset + limit],
            "more": offset + limit < len(text), "next_offset": offset + limit if offset + limit < len(text) else None}

def path(con, a_ref, b_ref, depth=3):
    a, b = resolve(con, a_ref), resolve(con, b_ref)
    if len(a) != 1 or len(b) != 1:
        return {"error": "each end must match exactly one record", "from_matches": a[:10], "to_matches": b[:10]}
    a, b = a[0][0], b[0][0]
    adj = {}
    for x, y, kind, status in _q(con, "SELECT a_entity_id, b_entity_id, kind, status FROM links"):
        adj.setdefault(x, []).append((y, kind, status, "out")); adj.setdefault(y, []).append((x, kind, status, "in"))
    seen, q, found = {a: None}, deque([(a, 0)]), []
    prev = {a: []}
    while q:
        n, d = q.popleft()
        if d >= depth:
            continue
        for m, kind, status, dirn in adj.get(n, []):
            if m not in prev:
                prev[m] = prev[n] + [(n, m, kind, status, dirn)]
                if m == b:
                    found.append(prev[m])
                    continue
                q.append((m, d + 1))
    name = lambda i: (_q(con, "SELECT name FROM entities WHERE id=?", (i,)).fetchone() or ["?"])[0]
    chains = [[{"from": name(x), "to": name(y), "link": k, "status": s} for x, y, k, s, _ in c] for c in found]
    return {"from": name(a), "to": name(b), "depth": depth, "chains": chains, "note": "" if chains else f"no chain of {depth} or fewer recorded connections"}

def rules(con):
    out = []
    for r in _q(con, "SELECT kind, target_type, target_id, label, substr(note,1,300) AS note FROM case_rules WHERE active=1 ORDER BY kind"):
        d = dict(r)
        if d["target_type"] in ("entity",) or (d["target_type"] not in ("evidence", "field", "term", "link", "finding", "table")):
            n = _q(con, "SELECT name FROM entities WHERE id=?", (d["target_id"],)).fetchone()
            if n: d["record"] = n[0]
        if d["kind"] == "withhold_term":
            d["target_id"] = "[withheld]"
        out.append(d)
    return {"rules": out}

