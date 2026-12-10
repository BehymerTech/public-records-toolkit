"""Street addresses: one normal form, so the same place written five ways is one Address entity. Standard library only.

    normalize("1831 Examplewood Dr., Riverton 45406 (agent); Doe at 3012 ...")
        -> {"street": "1831 EXAMPLEWOOD DR", "zip": "45406", "key": "1831 EXAMPLEWOOD DR|45406"}

What it does: upper-cases, drops parentheticals and anything after a semicolon, removes punctuation, abbreviates street types and directions
(Drive -> DR, West -> W), keeps the house number, street and type as the street key, and reads a 5-digit ZIP if there is one. P.O. boxes are
keyed by their number. A line with no recognisable street type or number has no key and is never matched.

Two Address entities are the same place when their street keys are equal and their ZIPs agree or one has none... except when a street key has
several different ZIPs among its entities: then only the entities with the SAME zip are joined and the ones with no ZIP are reported, not guessed.

tidy(con) joins those duplicates (undoable, through the same merges table as people) and fills in name_key for every Address. It is idempotent."""
import re

TYPES = {"DRIVE": "DR", "STREET": "ST", "AVENUE": "AVE", "ROAD": "RD", "BOULEVARD": "BLVD", "LANE": "LN", "COURT": "CT", "CIRCLE": "CIR", "PLACE": "PL",
         "PARKWAY": "PKWY", "HIGHWAY": "HWY", "TERRACE": "TER", "TRAIL": "TRL", "WAY": "WAY", "SQUARE": "SQ", "ALLEY": "ALY", "PIKE": "PIKE", "ROW": "ROW"}
SUFFIX = set(TYPES.values()) | {"AV", "BL", "DRV"}
DIRS = {"NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W", "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW"}
STATES = {"OH", "OHIO", "MI", "MICHIGAN", "IN", "KY", "PA"}

def normalize(text):
    s = str(text or "").upper()
    s = re.sub(r"\([^)]*\)", " ", s).split(";")[0]
    s = re.sub(r"[.,#]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    zm = re.findall(r"(?<![\d-])(\d{5})(?:-\d{4})?(?![\d-])", s)
    zip5 = zm[-1] if zm and not re.fullmatch(r"\d{5}", s.split(" ")[0]) else ""        # a leading 5-digit number is a house number
    m = re.match(r"^P ?O BOX (\d+)", s)
    if m:
        k = f"PO BOX {m.group(1)}"
        return {"street": k, "zip": zip5, "key": k + (f"|{zip5}" if zip5 else "")}
    toks = [DIRS.get(t, TYPES.get(t, t)) for t in s.split(" ")]
    if not toks or not re.fullmatch(r"\d+[A-Z]?", toks[0]):
        return {"street": "", "zip": zip5, "key": ""}
    end = next((i for i in range(2, len(toks)) if toks[i] in SUFFIX), None)
    if end is None:
        return {"street": "", "zip": zip5, "key": ""}
    street = " ".join(toks[:end + 1])
    return {"street": street, "zip": zip5, "key": street + (f"|{zip5}" if zip5 else "")}

def compatible(a, b):
    return bool(a["street"]) and a["street"] == b["street"] and (not a["zip"] or not b["zip"] or a["zip"] == b["zip"])

def find(con, name):
    """An existing Address entity for the same place as `name`, or None. Exact name first."""
    r = con.execute("SELECT id FROM entities WHERE type='Address' AND name=?", (str(name).strip(),)).fetchone()
    if r:
        return r[0]
    n = normalize(name)
    if not n["street"]:
        return None
    rows = [(i, normalize(nm)) for i, nm in con.execute("SELECT id, name FROM entities WHERE type='Address'")]
    hits = [i for i, x in rows if compatible(n, x)]
    zips = {x["zip"] for i, x in rows if x["street"] == n["street"] and x["zip"]}
    return hits[0] if len(hits) == 1 and (not n["zip"] or len(zips) <= 1 or n["zip"] in zips) and (n["zip"] or len(zips) <= 1) else None

def _weight(con, eid):
    return (con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=? OR related_entity_id=?", (eid, eid)).fetchone()[0]
            + con.execute("SELECT COUNT(*) FROM links WHERE a_entity_id=? OR b_entity_id=?", (eid, eid)).fetchone()[0])

def tidy(con):
    """Fill name_key and join duplicate Address entities. Returns {"joined": n, "unsure": [[names...]]}."""
    from . import merge
    rows = con.execute("SELECT id, name FROM entities WHERE type='Address'").fetchall()
    info = {i: normalize(nm) for i, nm in rows}
    names = dict(rows)
    for i, x in info.items():
        con.execute("UPDATE entities SET name_key=? WHERE id=? AND name_key!=?", (x["key"], i, x["key"]))
    by_street = {}
    for i, x in info.items():
        if x["street"]:
            by_street.setdefault(x["street"], []).append(i)
    joined, unsure = 0, []
    for street, ids in by_street.items():
        if len(ids) < 2:
            continue
        zips = {info[i]["zip"] for i in ids if info[i]["zip"]}
        groups = [ids] if len(zips) <= 1 else [[i for i in ids if info[i]["zip"] == z] for z in sorted(zips)] + [[i for i in ids if not info[i]["zip"]]]     # entries with no ZIP join each other only
        if len(zips) > 1:                                    # same street number under different ZIPs: join only like with like, report the rest
            unsure.append([names[i] for i in ids])
        for g in groups:
            if len(g) < 2:
                continue
            keep = max(g, key=lambda i: (_weight(con, i), -len(names[i])))
            merge.merge(con, keep, [i for i in g if i != keep], how="address-tidy")
            joined += len(g) - 1
    return {"joined": joined, "unsure": [u for u in unsure if u]}
