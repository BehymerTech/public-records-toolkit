"""Who else is at a person's address: other records in the case with an address fact at the same street address (a relative, a business
registered at the home, a committee's mailing address), and the other registrants a voter or court record lists there (co_resident facts).
Addresses are compared by datastore/addresses.normalize: the same house number, street and type, and ZIPs that agree (or one is missing). A unit
is not compared, so an apartment building gathers its tenants: the page says how many there are instead of implying a household.
Standard library only."""
from . import addresses

FIELDS = ("home_address", "address", "standard_address", "address_on_filing", "parcel_mailing_address", "registered_address", "mailing_address")
CO = "co_resident"
_cache = {}

def _index(con):
    q = f"SELECT f.id, f.entity_id, f.field, f.value, f.source_evidence, e.name, e.type FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field IN ({','.join('?' * len(FIELDS))})"
    fp = con.execute(f"SELECT COUNT(*), MAX(rowid), TOTAL(LENGTH(value)) FROM facts WHERE field IN ({','.join('?' * len(FIELDS))})", FIELDS).fetchone()
    if _cache.get("fp") != fp:
        by_street = {}
        for fid, eid, field, value, src, name, etype in con.execute(q, FIELDS):
            n = addresses.normalize(value)
            if n["street"]:
                by_street.setdefault(n["street"], []).append({"fact_id": fid, "entity_id": eid, "field": field, "value": value, "source_evidence": src or "", "name": name, "type": etype, "_n": n})
        _cache.update(fp=fp, by_street=by_street)
    return _cache["by_street"]

def same_address(con, entity_id, limit=40):
    """[{address, field, source_evidence, others: [...], others_total, co_residents: [...]}] for each distinct address on the record."""
    idx = _index(con)
    out, seen = [], []
    for fid, field, value, src in con.execute(f"SELECT id, field, value, source_evidence FROM facts WHERE entity_id=? AND field IN ({','.join('?' * len(FIELDS))}) ORDER BY field='home_address' DESC, field",
                                             (entity_id,) + FIELDS):
        n = addresses.normalize(value)
        if not n["street"] or any(addresses.compatible(n, m) for m in seen):         # the same place written another way: listed once
            continue
        seen.append(n)
        others, ids = [], set()
        for x in idx.get(n["street"], []):
            if x["entity_id"] == entity_id or x["entity_id"] in ids or not addresses.compatible(n, x["_n"]):
                continue
            ids.add(x["entity_id"])
            others.append({k: v for k, v in x.items() if k != "_n"})
        others.sort(key=lambda o: (o["type"] != "Person", o["name"].lower()))
        out.append({"address": value, "field": field, "source_evidence": src or "", "others": others[:limit], "others_total": len(others)})
    co = [dict(zip(("value", "note", "source_evidence"), r)) for r in con.execute("SELECT value, note, source_evidence FROM facts WHERE entity_id=? AND field=? ORDER BY value", (entity_id, CO))]
    if co:
        if out:
            out[0]["co_residents"] = co
        else:
            out.append({"address": "", "field": "", "source_evidence": "", "others": [], "others_total": 0, "co_residents": co})
    for o in out:
        o.setdefault("co_residents", [])
    return out
