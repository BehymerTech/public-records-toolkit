"""Add an entity by hand (any type) with the fields that type needs. Standard library only.
Person: first and last name (middle optional); optional state ID, birth year.  Business: name; optional entity number, EIN.
Address: street, city, 2-letter state, 5-digit ZIP.  Social: platform and handle (see social.py).
An entity that already exists (same person name, same business name, same address written another way) is reported, not duplicated, unless force=True for a person.
Raises ValueError (message for the user) when a required field is missing or malformed. The caller commits."""
import datetime, re
from . import edit, store

def _s(v, n=200):
    v = store.norm(str(v or ""))
    if len(v) > n:
        raise ValueError("a value is too long")
    return v

def create(con, type_, f, force=False):
    """Returns {"id", "name", "created": bool, "existing": [{"id","name"}]}. `existing` is non-empty (and created False) when something equal is already recorded."""
    f = f or {}
    desc = _s(f.get("description"), 1000)
    facts = []
    if type_ == "Person":
        first, middle, last = _s(f.get("first")), _s(f.get("middle")), _s(f.get("last"))
        if not first or not last:
            raise ValueError("a person needs a first and a last name")
        name = " ".join(x for x in (first, middle, last) if x)
        sid, yr = _s(f.get("state_id"), 40), _s(f.get("birth_year"), 4)
        if yr and not (yr.isdigit() and 1900 <= int(yr) <= datetime.date.today().year):
            raise ValueError("birth year is four digits, for example 1975")
        same = store.persons_named(con, name)
        if sid:
            hit = store.by_identifier(con, "state_id", sid)
            if hit:
                return {"id": hit, "name": con.execute("SELECT name FROM entities WHERE id=?", (hit,)).fetchone()[0], "created": False,
                        "existing": [{"id": hit, "name": con.execute("SELECT name FROM entities WHERE id=?", (hit,)).fetchone()[0]}], "reason": "that state ID"}
        if same and not force:
            return {"id": same[0], "name": name, "created": False, "reason": "that name",
                    "existing": [{"id": i, "name": con.execute("SELECT name FROM entities WHERE id=?", (i,)).fetchone()[0]} for i in same]}
        eid = store.add_entity(con, "Person", name, desc or ("Added by hand; identity not verified." if not sid else ""), "")
        facts = [("state_id", sid), ("birth_year", yr)]
    elif type_ == "Business":
        name = _s(f.get("name"))
        if not name:
            raise ValueError("a business needs a name")
        no, ein = _s(f.get("entity_no"), 40), _s(f.get("ein"), 20)
        if ein and not re.fullmatch(r"\d{2}-?\d{7}", ein):
            raise ValueError("an EIN looks like 12-3456789")
        hit = store.by_identifier(con, "state_id", store.ein_display(ein)) if ein else None
        if hit:                                     # the EIN is the organization's official ID: another name for a record already held
            hname = con.execute("SELECT name FROM entities WHERE id=?", (hit,)).fetchone()[0]
            return {"id": hit, "name": hname, "created": False, "existing": [{"id": hit, "name": hname}], "reason": "that EIN"}
        row = con.execute("SELECT id, name FROM entities WHERE type='Business' AND lower(name)=lower(?)", (name,)).fetchone()
        if row:
            return {"id": row[0], "name": row[1], "created": False, "existing": [{"id": row[0], "name": row[1]}], "reason": "that name"}
        eid = store.add_entity(con, "Business", name, desc, "")
        facts = [("entity_no", no), ("ein", ein)]
    elif type_ == "Address":
        street, city, st, zp = _s(f.get("street")), _s(f.get("city")), _s(f.get("state"), 2).upper(), _s(f.get("zip"), 10)
        if not (street and city and st and zp):
            raise ValueError("an address needs a street, city, state and ZIP")
        if not re.fullmatch(r"[A-Z]{2}", st):
            raise ValueError("state is two letters, for example OH")
        if not re.fullmatch(r"\d{5}(-\d{4})?", zp):
            raise ValueError("ZIP is five digits, for example 45402")
        name = f"{street}, {city}, {st} {zp}"
        before = con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        eid = store.named(con, "Address", name, desc, "")
        if con.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == before:
            n = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()[0]
            return {"id": eid, "name": n, "created": False, "existing": [{"id": eid, "name": n}], "reason": "that address"}
    elif type_ == "Social":
        from . import social
        eid, made = social.get_or_create(con, f.get("platform", ""), f.get("handle", ""), "", "", "ui")
        n = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()[0]
        return {"id": eid, "name": n, "created": made, "existing": [] if made else [{"id": eid, "name": n}], "reason": "that account"}
    else:
        raise ValueError("choose a type: Person, Business, Address or Social")
    for k, v in facts:
        if v:
            edit.add_fact(con, eid, k, v)
    n = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()[0]
    edit.log(con, eid, "create", value=n)
    return {"id": eid, "name": n, "created": True, "existing": []}
