"""County parcel index: the county auditor's tax roll (every parcel with its address, owner, mailing address, last sale and value) made searchable.

The auditor's bulk files sit in the case as evidence (investigation/evidence/raw-collections/county-property-*/Taxroll/TAXROLL_<date>.zip, 250,000+ parcels for
Montgomery County). A zip cannot be searched, so build() reads the newest roll once into a small SQLite file beside the case database
(datastore/county-parcels.db). Nothing in case.db changes. lookup_address() and lookup_owner() then answer in milliseconds, for scripts and for the AI pass:
    "100 Sample Ct, Riverton 45406"  ->  [{"parcel_id": "X00 00001 0002", "owner": "ROE CASEY A", "sale_date": "2020-09-25", "sale_price": 143000, ...}]
Addresses are compared in the toolkit's normal form (addresses.normalize): Drive/DR, West/W, punctuation and case do not matter. Owner names are in the county's
LAST FIRST MIDDLE order and are matched word by word. The roll is a public record: report what it says and where it came from, and treat a match on address alone as a
lead (an owner can differ from the person living there)."""
import csv, datetime as dt, hashlib, io, re, sqlite3, zipfile
from pathlib import Path
from . import addresses

DB_NAME = "county-parcels.db"
TAG = "county-tax-roll"        # loaded_from of every fact this module writes, followed by the roll file it came from
COLUMNS = {"parcel_id": "PARCELID", "location": "PARCELLOCATION", "zip": "PARCEL LOCATION ZIP", "city": "CITY/TOWNSHIP", "owner1": "OWNERNAME1", "owner2": "OWNERNAME2",
           "mail_name": "MAILINGNAME1", "mail1": "PADDR1", "mail2": "PADDR2", "mail3": "PADDR3", "cls": "CLS", "luc": "LUC", "assessed": "ASMTTOTAL", "sale_date": "SALESDTE",
           "sale_price": "PRICE", "year_built": "YRBL", "owner_occ": "OWNOCC", "net_delinquent": "NETDELQ", "tax_year": "TXYR"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS parcel (parcel_id TEXT PRIMARY KEY, location TEXT, loc_key TEXT, zip TEXT, city TEXT, owner1 TEXT, owner2 TEXT, owner_words TEXT, mail_name TEXT,
  mail1 TEXT, mail2 TEXT, mail3 TEXT, cls TEXT, luc TEXT, assessed REAL, sale_date TEXT, sale_price REAL, year_built TEXT, owner_occ TEXT, net_delinquent REAL, tax_year TEXT);
CREATE INDEX IF NOT EXISTS ix_parcel_loc ON parcel(loc_key);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

def find_source(case_dir):
    """The newest TAXROLL zip under the case's raw collections, or None."""
    hits = sorted(Path(case_dir).glob("investigation/evidence/raw-collections/*/Taxroll/TAXROLL_*.zip"), key=lambda p: (p.name, str(p)))
    return hits[-1] if hits else None

def db_path(case_dir):
    return Path(case_dir) / "datastore" / DB_NAME

def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None

def _date(s):
    for f in ("%d-%b-%y", "%d-%b-%Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s.strip().title(), f).date().isoformat()
        except ValueError:
            continue
    return ""

def _words(name):
    return " ".join(re.findall(r"[a-z0-9]+", str(name or "").lower()))

def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def build(case_dir, source=None, out=None, log=lambda m: None):
    """Read the tax roll into the index (replacing any earlier one). Returns {"rows", "source", "db"}."""
    src = Path(source) if source else find_source(case_dir)
    if src is None or not src.exists():
        raise FileNotFoundError("no TAXROLL_*.zip found under the case's raw collections; pass the file with --source")
    dest = Path(out) if out else db_path(case_dir)
    tmp = dest.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    n = 0
    with zipfile.ZipFile(src) as z:
        name = next(x for x in z.namelist() if x.lower().endswith(".csv"))
        with z.open(name) as raw:
            r = csv.reader(io.TextIOWrapper(raw, encoding="cp1252", errors="replace", newline=""))
            head = [h.strip() for h in next(r)]
            at = {k: head.index(v) for k, v in COLUMNS.items() if v in head}
            batch = []
            for row in r:
                g = lambda k: row[at[k]].strip() if k in at and at[k] < len(row) else ""
                loc = g("location")
                if not g("parcel_id"):
                    continue
                key = addresses.normalize(loc + " " + g("zip"))
                batch.append((g("parcel_id"), loc, key["street"], g("zip")[:5], g("city"), g("owner1"), g("owner2"), _words(g("owner1") + " " + g("owner2")), g("mail_name"),
                              g("mail1"), g("mail2"), g("mail3"), g("cls"), g("luc"), _num(g("assessed")), _date(g("sale_date")), _num(g("sale_price")), g("year_built"),
                              g("owner_occ"), _num(g("net_delinquent")), g("tax_year")))
                if len(batch) >= 5000:
                    con.executemany("INSERT OR REPLACE INTO parcel VALUES (" + ",".join("?" * 21) + ")", batch); n += len(batch); batch = []; log(f"{n} parcels")
            if batch:
                con.executemany("INSERT OR REPLACE INTO parcel VALUES (" + ",".join("?" * 21) + ")", batch); n += len(batch)
    con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [("source", str(src)), ("source_sha256", _sha(src)), ("built", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")), ("rows", str(n))])
    con.commit(); con.close()
    tmp.replace(dest)
    return {"rows": n, "source": str(src), "db": str(dest)}

def open_index(case_dir):
    """A read-only connection to the index, or None when it has not been built."""
    p = db_path(case_dir)
    if not p.exists():
        return None
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con

def info(con):
    return dict(con.execute("SELECT k, v FROM meta").fetchall())

def _row(r, how):
    d = dict(r)
    d["owner"] = " / ".join(x for x in (d.pop("owner1"), d.pop("owner2")) if x)
    d.pop("owner_words", None); d.pop("loc_key", None)
    d["match"] = how
    return d

def lookup_address(con, text, limit=10):
    """Parcels at an address (street key equal; the ZIP must agree when both have one). A unit or a second parcel at the same address returns every parcel."""
    n = addresses.normalize(text)
    if not n["street"]:
        return []
    rows = con.execute("SELECT * FROM parcel WHERE loc_key=? ORDER BY parcel_id LIMIT ?", (n["street"], limit * 3)).fetchall()
    return [_row(r, "address") for r in rows if not n["zip"] or not r["zip"] or n["zip"] == r["zip"]][:limit]

def lookup_owner(con, name, limit=25):
    """Parcels whose owner line contains every word of the name (any order: the county writes LAST FIRST MIDDLE)."""
    ws = _words(name).split()
    if not ws:
        return []
    cond = " AND ".join("owner_words LIKE ?" for _ in ws)
    rows = con.execute(f"SELECT * FROM parcel WHERE {cond} ORDER BY owner1, parcel_id LIMIT ?", [f"%{w}%" for w in ws] + [limit]).fetchall()
    return [_row(r, "owner") for r in rows]

ADDR_RX = re.compile(r"\b(\d{1,6}[A-Za-z]?\s+(?:[NSEW]\.?\s+|North\s+|South\s+|East\s+|West\s+)?[A-Za-z0-9'.\-]+(?:\s+[A-Za-z0-9'.\-]+){0,3}?\s+(?:" + "|".join(sorted(set(list(addresses.TYPES) + list(addresses.TYPES.values())), key=len, reverse=True)) + r")\b\.?)", re.I)

def addresses_in(text, limit=15):
    """Street addresses written in a text (OCR text of a filing, say), in normal form, first appearance first."""
    out, seen = [], set()
    for m in ADDR_RX.finditer(text or ""):
        n = addresses.normalize(m.group(1))
        if n["street"] and n["street"] not in seen:
            seen.add(n["street"]); out.append(n["street"])
            if len(out) >= limit:
                break
    return out

def describe(p):
    """One plain line for a parcel, for people and for the AI pass."""
    sale = f"; last sale {p['sale_date'] or 'date not given'}" + (f" for ${p['sale_price']:,.0f}" if p.get("sale_price") else "") if p.get("sale_date") or p.get("sale_price") else ""
    mail = ", ".join(x for x in (p.get("mail1"), p.get("mail2"), p.get("mail3")) if x)
    return f"{p['location']} {p['zip']}: parcel {p['parcel_id']}, owner {p['owner'] or 'not given'}" + (f", mailing address {mail}" if mail and (p.get("mail1") or "").upper() != p["location"].upper() else "") + sale + (f"; assessed ${p['assessed']:,.0f}" if p.get("assessed") else "") + f" (county tax roll {p.get('tax_year', '')})"

def context_for(case_dir, text, max_addresses=8, per_address=3):
    """For the AI pass: the county's record for each street address written in `text`: [{"address", "parcels": [one-line descriptions]}]. [] when there is no index
    or no address matches. Read-only; says only what the tax roll says."""
    con = open_index(case_dir)
    if con is None:
        return []
    try:
        out = []
        for street in addresses_in(text, limit=max_addresses * 2):
            ps = lookup_address(con, street, limit=per_address)
            if ps:
                out.append({"address": street, "parcels": [describe(p) for p in ps]})
            if len(out) >= max_addresses:
                break
        return out
    finally:
        con.close()

def compare_case(case_con, pcon, limit=500):
    """For each Address in the case that is in the county: who the roll says owns it, and what the case already records. [{address, entity_id, county_owner, recorded_owner, agrees}]."""
    out = []
    for eid, name in case_con.execute("SELECT id, name FROM entities WHERE type='Address' ORDER BY name LIMIT ?", (limit,)):
        ps = lookup_address(pcon, name, limit=3)
        if not ps:
            continue
        rec = [r[0] for r in case_con.execute("SELECT value FROM facts WHERE entity_id=? AND field IN ('parcel_owner','owner') AND loaded_from NOT LIKE ?", (eid, TAG + "%"))]
        owners = [p["owner"] for p in ps]
        agrees = None if not rec else any(_words(a) == _words(b) or set(_words(a).split()) <= set(_words(b).split()) or set(_words(b).split()) <= set(_words(a).split()) for a in rec for b in owners)
        out.append({"address": name, "entity_id": eid, "county_owner": owners, "recorded_owner": rec, "agrees": agrees})
    return out

def enrich(con, case_dir):
    """Check every Address in the case that has not been checked against the current roll, and record what the roll says as facts (parcel_id, parcel_owner,
    parcel_mailing_address, parcel_last_sale, parcel_assessed), each marked loaded_from "county-tax-roll:<file>" with the parcel id as its record_ref, so they are
    deterministic, repeatable and distinguishable from hand-entered owners. An address with no match gets one county_roll_check "no match" fact so it is not
    retried until the roll is rebuilt. Where the roll's owner and an owner already recorded disagree, a tag-able fact county_owner_differs is added.
    Does nothing (returns {}) when the index has not been built. Returns {"checked", "matched", "unmatched", "differs"}."""
    from . import store
    pcon = open_index(case_dir)
    if pcon is None:
        return {}
    try:
        tag = f"{TAG}:{Path(info(pcon).get('source', '')).name}"
        rep = {"checked": 0, "matched": 0, "unmatched": 0, "differs": 0}
        todo = con.execute("SELECT id, name FROM entities WHERE type='Address' AND id NOT IN (SELECT entity_id FROM facts WHERE loaded_from=?)", (tag,)).fetchall()
        for eid, name in todo:
            rep["checked"] += 1
            ps = lookup_address(pcon, name, limit=5)
            if not ps:
                store.add_fact(con, eid, "county_roll_check", "no match", note="not found in the county tax roll", tier="T1", loaded_from=tag); rep["unmatched"] += 1
                continue
            rep["matched"] += 1
            prior = [r[0] for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field IN ('parcel_owner','owner') AND loaded_from NOT LIKE ?", (eid, TAG + "%"))]
            for p in ps:
                ref = p["parcel_id"]
                put = lambda f, v, d=None: store.add_fact(con, eid, f, v, note=f"county tax roll {p.get('tax_year', '')}, parcel {ref}", date=d, tier="T1", record_ref=ref, loaded_from=tag)
                put("parcel_id", ref)
                if p["owner"]:
                    put("parcel_owner", p["owner"])
                mail = ", ".join(x for x in (p["mail1"], p["mail2"], p["mail3"]) if x)
                if mail:
                    put("parcel_mailing_address", mail)
                if p["sale_date"] or p["sale_price"]:
                    put("parcel_last_sale", (f"${p['sale_price']:,.0f}" if p["sale_price"] else "price not given"), p["sale_date"] or None)
                if p["assessed"]:
                    put("parcel_assessed", f"${p['assessed']:,.0f}")
                if prior and not any(_same(a, p["owner"]) for a in prior):
                    put("county_owner_differs", f"roll: {p['owner']}; case: {', '.join(prior)}"); rep["differs"] += 1
        return rep
    finally:
        pcon.close()

def _same(a, b):
    x, y = set(_words(a).split()), set(_words(b).split())
    return bool(x and y) and (x <= y or y <= x)
