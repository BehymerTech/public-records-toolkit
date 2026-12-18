"""Find entities that may be the same person, business or address, and tag them `duplicate` so a person can check and merge. Standard library only.

Nothing is merged here. Each candidate pair gets a reason and a confidence (high | possible); every member of a group of candidates carries the tag
`duplicate` (source `rule`) whose basis names the others, so the entity page and the Entities list can filter on it and the Merge dialog (merge.check) does the
safety checks. Removing the tag from an entity by hand records "not a duplicate": the rule never puts it back on that entity.

People (compared inside a surname block; never across different surnames except a swapped first/last name):
  same-name        the same name key on two separate entities (e.g. different sources that were never joined)           high
  middle-name      same first and last name, one adds a middle name or initial that does not contradict the other        high (initial) / possible (whole word)
  initial          one first name is just the initial of the other ("J. Smith" / "John Smith")                           possible
  one-letter       first names differ by one letter, same surname ("Kaylin" / "Kaylina", an OCR or typing slip)           possible
  swapped          first and last name reversed ("Tamsey Kaylin" / "Kaylin Tamsey")                                      possible
Only an initial counts as high for middle-name; a whole extra name word (a maiden or hyphenated name, or an OCR slip) is only "possible". same-name is high only when at
most one state ID is known across everyone with that name, so several real people sharing a name are never offered as sure matches.
A name family that appears with more than one generation suffix (Vince / Vince II / Vince III) is never "high": an unsuffixed name could be any of them.
A pair is dropped when the records prove the people differ: different state IDs, different birth years or dates, a different suffix (Jr./Sr./II...), or one is an
"AMBIGUOUS NAME" bucket (those are never merged).
Businesses and addresses: the same name after dropping punctuation, "the", legal endings (inc, llc, corp...) and street-word spelling (street/st); or the same entity number.
"""
import re
from . import store

TAG = "duplicate"
SUFFIX = {"jr", "sr", "ii", "iii", "iv", "v"}
LEGAL = {"inc", "incorporated", "llc", "ltd", "corp", "corporation", "co", "company", "the", "pllc", "llp", "lp", "of"}
STREET = {"street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "boulevard": "blvd", "lane": "ln", "court": "ct", "place": "pl", "suite": "ste", "north": "n", "south": "s", "east": "e", "west": "w", "apartment": "apt", "highway": "hwy", "circle": "cir", "parkway": "pkwy"}
BLOCK_MAX = 400

def _vals(con, field):
    out = {}
    for eid, v in con.execute("SELECT entity_id, value FROM facts WHERE field=? AND value!=''", (field,)):
        out.setdefault(eid, set()).add(v)
    return out

def _parts(key):
    toks = key.split()
    suf = [t for t in toks if t in SUFFIX]
    toks = [t for t in toks if t not in SUFFIX]
    if len(toks) < 2:
        return None
    return toks[0], toks[1:-1], toks[-1], "".join(suf)

def _one_letter(a, b):
    if a == b or min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    s, l = sorted((a, b), key=len)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))

def person_reason(a, b):
    """Why two parsed names may be one person, as (reason, confidence), or None."""
    (f1, m1, l1, s1), (f2, m2, l2, s2) = a, b
    if s1 != s2:
        return None
    if (f1, m1, l1) == (f2, m2, l2):
        return "same-name", "high"
    if f1 == l2 and l1 == f2 and not m1 and not m2:
        return "swapped", "possible"
    if l1 != l2 and not (m1 or m2):
        return None
    if f1 == f2 and l1 == l2:
        i, j = (m1, m2) if len(m1) <= len(m2) else (m2, m1)
        if all(x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y)) for x, y in zip(i, j)):
            extra = j[len(i):]
            # an initial ("Angela L. Whitcomb") is safe to join; a whole extra word may be a maiden name or a hyphenated surname that the key flattened, so a person checks it
            return "middle-name", "high" if all(len(x) == 1 for x in extra) else "possible"
        return None
    if l1 == l2:
        if (len(f1) == 1 and f2.startswith(f1)) or (len(f2) == 1 and f1.startswith(f2)):
            return "initial", "possible"
        if _one_letter(f1, f2) and m1 == m2:
            return "one-letter", "possible"
    return None

def _differ(a, b, *maps):
    return any(m.get(a) and m.get(b) and not (m[a] & m[b]) for m in maps)

def _endings(name):
    return frozenset(w for w in re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split() if w in LEGAL - {"the", "of"})

def _company_key(name):
    t = re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&", " and "))
    return " ".join(STREET.get(w, w) for w in t.split() if w not in LEGAL)

def separate(con, a, b, reason="", actor=""):
    """Record that two records are different people (or businesses): the pair is never a duplicate candidate again and a join of them is refused.
    The reason says what showed it (for example both names on different lines of the same meeting's HR list). The caller commits."""
    if a == b:
        raise ValueError("a record cannot be different from itself")
    x, y = sorted((a, b))
    con.execute("INSERT OR REPLACE INTO not_duplicates(a,b,reason,actor,created) VALUES (?,?,?,?,?)", (x, y, str(reason)[:500], actor, store.today()))

def separated(con):
    """Every pair recorded as different, as a set of frozensets."""
    return {frozenset(r) for r in con.execute("SELECT a, b FROM not_duplicates")}

def candidates(con):
    """[(id_a, id_b, reason, confidence)] for every pair that may be the same entity (pairs recorded as different are left out)."""
    apart = separated(con)
    return [c for c in _candidates(con) if frozenset(c[:2]) not in apart]

def _candidates(con):
    state, years, dates = _vals(con, "state_id"), _vals(con, "birth_year"), _vals(con, "birth_date")
    buckets = {r[0] for r in con.execute("SELECT entity_id FROM facts WHERE field='bucket'")}
    out = []
    blocks, swaps = {}, {}
    for eid, key in con.execute("SELECT id, name_key FROM entities WHERE type='Person' AND name_key!=''"):
        if eid in buckets:
            continue
        p = _parts(key)
        if p:
            blocks.setdefault(p[2], []).append((eid, p)); swaps.setdefault(frozenset((p[0], p[2])), []).append((eid, p))
    # a family that shares a first and last name across generations (Sr., II, III, or none) can never be a sure match: a name without a suffix could be any of them
    gens = {}
    for grp in blocks.values():
        for e, p in grp:
            gens.setdefault((p[0], p[2]), set()).add(p[3])
    seen = set()
    for grp in list(blocks.values()) + [v for v in swaps.values() if len({e for e, _ in v}) > 1]:
        if len(grp) > BLOCK_MAX:
            continue
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                (a, pa), (b, pb) = grp[i], grp[j]
                if a == b or (a, b) in seen or (b, a) in seen:
                    continue
                r = person_reason(pa, pb)
                if r and r[0] == "same-name":
                    ids = set().union(*(state.get(e, set()) for e, p in blocks[pa[2]] if p == pa))
                    if len(ids) > 1:
                        r = ("same-name", "possible")
                if r and r[1] == "high" and len(gens.get((pa[0], pa[2]), ())) > 1:
                    r = (r[0], "possible")
                if r and not _differ(a, b, state, years, dates):
                    seen.add((a, b)); out.append((a, b, *r))
    for typ, ident in (("Business", "entity_no"), ("Address", "")):
        ents = con.execute("SELECT id, name FROM entities WHERE type=?", (typ,)).fetchall()
        by_key, by_no = {}, {}
        nos = _vals(con, ident) if ident else {}
        for eid, name in ents:
            k = _company_key(name)
            if k:
                by_key.setdefault(k, []).append(eid)
            for n in nos.get(eid, ()):
                by_no.setdefault(n, []).append(eid)
        nm = dict(ents)
        for group, why in [(g, "same-name") for g in by_key.values()] + [(g, "same-entity-number") for g in by_no.values()]:
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    if (group[i], group[j]) not in seen and (group[j], group[i]) not in seen:
                        # "Acme LLC" and "Acme Inc." can be two real companies: unlike legal endings are only possible matches, except when the entity number is the same
                        conf = "high" if why == "same-entity-number" or typ == "Address" or _endings(nm[group[i]]) == _endings(nm[group[j]]) else "possible"
                        seen.add((group[i], group[j])); out.append((group[i], group[j], why, conf))
    return out

def near_matches(con, eid):
    """People whose name is close to (not the same as) this person's and who the records do not rule out: [(id, reason, confidence)]. Used to decide whether a
    newly attached name needs an identity check; an exact name match never does."""
    row = con.execute("SELECT name_key FROM entities WHERE id=? AND type='Person'", (eid,)).fetchone()
    mine = _parts(row[0]) if row else None
    if not mine:
        return []
    state, years, dates = _vals(con, "state_id"), _vals(con, "birth_year"), _vals(con, "birth_date")
    buckets = {r[0] for r in con.execute("SELECT entity_id FROM facts WHERE field='bucket'")}
    out = []
    for oid, key in con.execute("SELECT id, name_key FROM entities WHERE type='Person' AND id!=? AND name_key!='' AND (name_key LIKE ? OR name_key LIKE ?)", (eid, f"%{mine[2]}", f"{mine[2]} %")):
        other = _parts(key)
        if not other or oid in buckets:
            continue
        r = person_reason(mine, other)
        if r and not _differ(eid, oid, state, years, dates):
            out.append((oid, *r))
    return out

def refresh(con):
    """Recompute the `duplicate` tag. Returns {"pairs", "tagged", "removed"}. The caller commits."""
    if con.execute("SELECT 1 FROM tag_defs WHERE id=?", (TAG,)).fetchone() is None:
        con.execute("INSERT INTO tag_defs(id,label,description,important,color,source,rule_json,position,created) VALUES (?,?,?,?,?,'manual','',?,?)",
                    (TAG, "Duplicate?", "Possible duplicate of another entity (same or very similar name, nothing in the records that proves them different). Check and merge, or remove this tag to say they are different.", 1, "warn", 900, store.today()))
    pairs = candidates(con)
    names = dict(con.execute("SELECT id, name FROM entities"))
    notes = {}
    for a, b, reason, conf in pairs:
        notes.setdefault(a, []).append((b, reason, conf)); notes.setdefault(b, []).append((a, reason, conf))
    existing = {r[0]: r[1] for r in con.execute("SELECT entity_id, source FROM entity_tags WHERE tag_id=?", (TAG,))}
    added = 0
    for eid, others in notes.items():
        if existing.get(eid) in ("manual", "suppressed"):
            continue
        basis = "; ".join(f"{names[o]} ({r}, {c})" for o, r, c in sorted(others, key=lambda x: (x[2] != "high", names[x[0]]))[:4])
        basis = ("Possible duplicate of: " + basis + (f"; +{len(others) - 4} more" if len(others) > 4 else ""))[:300]
        if existing.get(eid) != "rule":
            added += 1
        con.execute("INSERT OR REPLACE INTO entity_tags(entity_id,tag_id,source,basis,created) VALUES (?,?,'rule',?,?)", (eid, TAG, basis, store.today()))
    stale = [e for e, s in existing.items() if s == "rule" and e not in notes]
    for e in stale:
        con.execute("DELETE FROM entity_tags WHERE entity_id=? AND tag_id=? AND source='rule'", (e, TAG))
    return {"pairs": len(pairs), "tagged": len(notes), "added": added, "removed": len(stale)}


def _components(pairs):
    parent = {}
    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for a, b, *_ in pairs:
        parent[find(a)] = find(b)
    groups = {}
    for x in list(parent):
        groups.setdefault(find(x), []).append(x)
    return list(groups.values())

def merge_high(con, dry_run=False, how="auto-duplicate"):
    """Merge every group whose pairs are all high-confidence and whose merge.check finds no conflict. Anything else is left tagged for a person.
    The record with the most facts (then one that has an ID) is kept. Each merge is logged in `merges` and can be undone. Returns a report."""
    from . import merge
    pairs = candidates(con)
    high = [p for p in pairs if p[3] == "high"]
    soft = {x for p in pairs if p[3] != "high" for x in p[:2]}
    names = dict(con.execute("SELECT id, name FROM entities"))
    done, skipped = [], []
    for grp in _components(high):
        if any(x in soft for x in grp):                                  # also tied to a weaker candidate: a person decides the whole group
            skipped.append((sorted(names[x] for x in grp), "also a weaker match with another record")); continue
        weight = lambda e: (con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (e,)).fetchone()[0], bool(con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field IN ('state_id','ein','entity_no')", (e,)).fetchone()))
        keep = max(grp, key=weight)
        lose = [x for x in grp if x != keep]
        try:
            chk = merge.check(con, [keep] + lose)
        except merge.MergeError as e:
            skipped.append((sorted(names[x] for x in grp), str(e))); continue
        if chk["conflicts"]:
            skipped.append((sorted(names[x] for x in grp), "; ".join(chk["conflicts"]))); continue
        row = {"kept": names[keep], "lost": [names[x] for x in lose]}
        if not dry_run:
            row["facts_moved"] = merge.merge(con, keep, lose, how=how)["facts_moved"]
        done.append(row)
    return {"merged": done, "skipped": skipped, "dry_run": dry_run}
