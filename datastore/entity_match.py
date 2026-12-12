"""Find the records in the case that a name probably means. Used when a proposed change names someone or something and no record has exactly that name.

A name is reduced to its words: lower case, punctuation gone, legal endings (Inc., LLC, Ltd., Corp., Co., LLP, "The", "of") dropped, street abbreviations unified. Then:
  1.0  same words        "Ohexas Creatives" and "Ohexas Creatives Ltd." (an ending that differs, Ltd. vs LLC, is never enough to keep two names apart)
  0.9  same words, order swapped, or one more word of the same kind ("Quarter Note Club" and "Quarter Note Club Inc.")
  0.8  one name's words all appear in the other's (at least two words)
  0.7  spelled almost the same (one or two letters off)
  0.6  most words shared
Anything under 0.6 is not offered. A name shared by several records returns all of them, best first, and the caller lets a person choose."""
import difflib, re
from . import store
from .duplicates import LEGAL, STREET

def words(name):
    t = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower().replace("&", " and "))
    return [STREET.get(w, w) for w in t.split() if w not in LEGAL]

def score(qw, cw):
    """(score, why) for the query words against a candidate's words, or (0, '')."""
    if not qw or not cw:
        return 0.0, ""
    if qw == cw:
        return 1.0, "same name apart from the legal ending"
    if sorted(qw) == sorted(cw):
        return 0.9, "same words in a different order"
    qs, cs = set(qw), set(cw)
    small, big = (qs, cs) if len(qs) <= len(cs) else (cs, qs)
    if small <= big and len(small) >= 2:
        return (0.9 if len(big) - len(small) <= 1 and len(small) >= 2 else 0.8), "one name contains the other"
    if len(qw) == len(cw):                                      # one word spelled a little differently, the others the same
        diff = [(x, y) for x, y in zip(qw, cw) if x != y]
        if len(diff) == 1 and min(len(diff[0][0]), len(diff[0][1])) >= 4 and difflib.SequenceMatcher(None, *diff[0]).ratio() >= 0.8:
            return 0.7, "spelled almost the same"
    j = len(qs & cs) / len(qs | cs)
    if j >= 0.6 and len(qs & cs) >= 2:
        return 0.6, "most words are shared"
    return 0.0, ""

def find(con, name, types=None, limit=6, exclude=()):
    """[{id, type, name, score, why}] best first. `types` limits the kinds of record ('Business', 'Person', 'Address', 'Social')."""
    qw = words(name)
    if not qw:
        return []
    out = []
    types = tuple(types or ("Business", "Person", "Address"))
    first = qw[0][:3]
    rows = con.execute(f"SELECT id, type, name FROM entities WHERE type IN ({','.join('?' * len(types))})", types)
    for eid, t, n in rows:
        if eid in exclude:
            continue
        cw = words(n)
        if not cw or (cw[0][:3] != first and not (set(qw) & set(cw))):                   # nothing shared and a different start: not worth scoring
            continue
        s, why = score(qw, cw)
        if s:
            out.append({"id": eid, "type": t, "name": n, "score": s, "why": why})
    out.sort(key=lambda x: (-x["score"], x["type"] != "Business", x["name"]))
    return out[:limit]
