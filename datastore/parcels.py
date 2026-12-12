"""County parcel index: the county auditor's tax roll (every parcel with its address, owner, mailing address, last sale and value) made searchable.

The auditor's bulk files sit in the case as evidence (investigation/evidence/raw-collections/county-property-*/Taxroll/TAXROLL_<date>.zip, 250,000+ parcels for
Montgomery County). A zip cannot be searched, so build() reads the newest roll once into a small SQLite file beside the case database
(datastore/county-parcels.db). Nothing in case.db changes. lookup_address() and lookup_owner() then answer in milliseconds, for scripts and for the AI pass:
    "100 Sample Ct, Riverton 45406"  ->  [{"parcel_id": "X00 00001 0002", "owner": "ROE CASEY A", "sale_date": "2020-09-25", "sale_price": 143000, ...}]
Addresses are compared in the toolkit's normal form (addresses.normalize): Drive/DR, West/W, punctuation and case do not matter. Owner names are in the county's
LAST FIRST MIDDLE order and are matched word by word. The roll is a public record: report what it says and where it came from, and treat a match on address alone as a
lead (an owner can differ from the person living there)."""
import csv, datetime as dt, hashlib, io, json, re, sqlite3, urllib.parse, urllib.request, zipfile
from pathlib import Path
from . import addresses

DB_NAME = "county-parcels.db"
COLUMNS = {"parcel_id": "PARCELID", "location": "PARCELLOCATION", "zip": "PARCEL LOCATION ZIP", "city": "CITY/TOWNSHIP", "owner1": "OWNERNAME1", "owner2": "OWNERNAME2",
           "mail_name": "MAILINGNAME1", "mail1": "PADDR1", "mail2": "PADDR2", "mail3": "PADDR3", "cls": "CLS", "luc": "LUC", "assessed": "ASMTTOTAL", "sale_date": "SALESDTE",
           "sale_price": "PRICE", "year_built": "YRBL", "owner_occ": "OWNOCC", "net_delinquent": "NETDELQ", "tax_year": "TXYR"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS parcel (parcel_id TEXT PRIMARY KEY, location TEXT, loc_key TEXT, zip TEXT, city TEXT, owner1 TEXT, owner2 TEXT, owner_words TEXT, mail_name TEXT,
  mail1 TEXT, mail2 TEXT, mail3 TEXT, cls TEXT, luc TEXT, assessed REAL, sale_date TEXT, sale_price REAL, year_built TEXT, owner_occ TEXT, net_delinquent REAL, tax_year TEXT);
CREATE INDEX IF NOT EXISTS ix_parcel_loc ON parcel(loc_key);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

def load_sources(case_dir):
    """The county sources an investigator has set up in config/county-sources.yaml: [{id, county, state, fips, type, file, encoding, columns}]. [] when there is none.
    Each source says which county it covers and where its parcel list is (a CSV, or a zip holding one; the newest file matching a glob is used)."""
    p = Path(case_dir) / "config" / "county-sources.yaml"
    if not p.exists():
        return []
    import yaml
    out = []
    for x in (yaml.safe_load(p.read_text()) or {}).get("sources") or []:
        if isinstance(x, dict) and x.get("id"):
            out.append({**x, "id": re.sub(r"[^a-z0-9-]+", "-", str(x["id"]).lower()).strip("-"), "fips": str(x.get("fips") or "")})
    return out

def source_for(case_dir, county="", state="", fips=""):
    """The configured source covering a county (by FIPS code, else by name and state), or None."""
    cw = _words(re.sub(r"(?i)\bcounty\b", "", county or ""))
    for sp in load_sources(case_dir):
        if fips and sp["fips"] == str(fips):
            return sp
        if cw and _words(sp.get("county", "")) == cw and (not state or not sp.get("state") or str(sp["state"]).upper() == state.upper()):
            return sp
    return None

def find_source(case_dir, spec=None):
    """The file to read: the newest match of the source's `file` glob (relative to the case), or, with no spec, the newest TAXROLL zip in the raw collections."""
    if spec and spec.get("file"):
        hits = sorted(Path(case_dir).glob(spec["file"]), key=lambda p: (p.name, str(p)))
    else:
        hits = sorted(Path(case_dir).glob("investigation/evidence/raw-collections/*/Taxroll/TAXROLL_*.zip"), key=lambda p: (p.name, str(p)))
    return hits[-1] if hits else None

def db_path(case_dir, sid=""):
    return Path(case_dir) / "datastore" / (f"county-parcels-{sid}.db" if sid else DB_NAME)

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

def build(case_dir, source=None, out=None, log=lambda m: None, spec=None):
    """Read the tax roll into the index (replacing any earlier one). Returns {"rows", "source", "db"}."""
    spec = spec or {}
    src = Path(source) if source else find_source(case_dir, spec)
    if src is None or not src.exists():
        raise FileNotFoundError("no parcel file found" + (f" matching {spec['file']}" if spec.get("file") else " (TAXROLL_*.zip under the raw collections)") + "; pass the file with --source")
    dest = Path(out) if out else db_path(case_dir, spec.get("id", ""))
    cols = {**COLUMNS, **(spec.get("columns") or {})}
    tmp = dest.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    n = 0
    enc = spec.get("encoding") or "cp1252"
    zf = zipfile.ZipFile(src) if src.suffix.lower() == ".zip" else None
    with (zf.open(next(x for x in zf.namelist() if x.lower().endswith(".csv"))) if zf else open(src, "rb")) as raw:
        if True:
            r = csv.reader(io.TextIOWrapper(raw, encoding=enc, errors="replace", newline=""))
            head = [h.strip() for h in next(r)]
            at = {k: head.index(v) for k, v in cols.items() if v in head}
            if "location" not in at:
                raise ValueError("the parcel file has no address column: set columns.location in county-sources.yaml to its heading")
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

def open_index(case_dir, sid=""):
    """A read-only connection to the index, or None when it has not been built."""
    p = db_path(case_dir, sid)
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
    out = []
    for sid in [x["id"] for x in load_sources(case_dir)] or [""]:
        con = open_index(case_dir, sid)
        if con is None:
            continue
        try:
            for street in addresses_in(text, limit=max_addresses * 2):
                ps = lookup_address(con, street, limit=per_address)
                if ps:
                    out.append({"address": street, "parcels": [describe(p) for p in ps]})
                if len(out) >= max_addresses:
                    break
        finally:
            con.close()
    return out

def compare_case(case_con, pcon, limit=500):
    """For each Address in the case that is in the county: who the roll says owns it, and what the case already records. [{address, entity_id, county_owner, recorded_owner, agrees}]."""
    out = []
    for eid, name in case_con.execute("SELECT id, name FROM entities WHERE type='Address' ORDER BY name LIMIT ?", (limit,)):
        ps = lookup_address(pcon, name, limit=3)
        if not ps:
            continue
        rec = [r[0] for r in case_con.execute("SELECT value FROM facts WHERE entity_id=? AND field IN ('parcel_owner','owner')", (eid,))]
        owners = [p["owner"] for p in ps]
        agrees = None if not rec else any(_words(a) == _words(b) or set(_words(a).split()) <= set(_words(b).split()) or set(_words(b).split()) <= set(_words(a).split()) for a in rec for b in owners)
        out.append({"address": name, "entity_id": eid, "county_owner": owners, "recorded_owner": rec, "agrees": agrees})
    return out


# ---- sources that are not a file: an ArcGIS layer or a JSON web service, searched live by address --------------------------------------------------------------------

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
ARC_FIELDS = {"location": ("SITEADDRESS", "SITE_ADDRESS", "SITEADDR", "SITUS", "SITUSADDRESS", "PROP_ADDR", "PROPADDR", "PROPERTY_ADDRESS", "FULLADDR", "FULL_ADDRESS", "ADDRESS", "LOCADDR", "ADDR"),
              "owner1": ("OWNER", "OWNER1", "OWNERNAME", "OWNER_NAME", "OWN_NAME", "OWNNAME", "TAXPAYER", "OWNER_1"),
              "parcel_id": ("PARCELID", "PARCEL_ID", "PARCELNO", "PARCEL", "PIN", "APN", "PARCEL_NUMBER", "PARCELNUMBER", "PID", "TAXID"),
              "owner2": ("OWNER2", "OWNERNAME2", "OWNER_2"), "mail1": ("MAILADDR", "MAIL_ADDR", "MAILADDRESS", "MAILING_ADDRESS", "PADDR1"), "zip": ("ZIP", "SITEZIP", "SITE_ZIP", "ZIPCODE"),
              "city": ("CITY", "SITECITY", "SITE_CITY"), "sale_date": ("SALEDATE", "SALE_DATE", "LASTSALEDATE"), "sale_price": ("SALEPRICE", "SALE_PRICE", "LASTSALEPRICE"),
              "assessed": ("ASSESSED", "TOTALVALUE", "TOTAL_VALUE", "APPRAISED", "MARKETVALUE")}
KEYS = ("parcel_id", "location", "zip", "city", "owner1", "owner2", "mail1", "mail2", "mail3", "sale_date", "sale_price", "assessed", "tax_year")

def http_json(url, params=None, headers=None):
    """GET a JSON document. Raises ValueError with a plain reason (an ArcGIS error arrives as HTTP 200 with an "error" object)."""
    full = url + (("?" + urllib.parse.urlencode(params)) if params else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})}), timeout=60) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        raise ValueError(f"{url} could not be read: {e}")
    if isinstance(d, dict) and isinstance(d.get("error"), dict):
        raise ValueError(f"{url} answered an error: {d['error'].get('message') or d['error']}")
    return d

def _dig(d, path):
    for k in [p for p in str(path or "").split(".") if p]:
        d = d.get(k) if isinstance(d, dict) else None
    return d

def remote_lookup(spec, address, fetch=None, limit=5):
    """Parcels at an address from a live source. type arcgis: a layer_url (the layer's own field names are recognised, or give `fields: {location: ..., owner1: ...}`);
    type json: a `url` with {address} {street} {number} {zip} placeholders, `records_path` (dotted path to the list of records, default the whole answer) and
    `fields` naming the record keys for ours. `headers` may carry an API key. Returns the same parcel dicts as lookup_address. `fetch(url, params, headers)` replaces the network (tests)."""
    fetch = fetch or http_json
    n = addresses.normalize(address)
    if not n["street"]:
        return []
    num, rest = n["street"].split(" ", 1)
    word = rest.split(" ")[0]
    fm = dict(spec.get("fields") or {})
    if spec.get("type") == "arcgis":
        layer = str(spec["layer_url"]).rstrip("/")
        names = [f["name"] for f in (fetch(layer, {"f": "json"}, None).get("fields") or [])]
        up = {x.upper(): x for x in names}
        for k, wanted in ARC_FIELDS.items():
            fm.setdefault(k, next((up[w] for w in wanted if w in up), ""))
        if not fm.get("location"):
            raise ValueError("the layer has no recognisable address field: name it under `fields: {location: ...}` in county-sources.yaml")
        lit = lambda v: str(v).replace("'", "''")
        d = fetch(layer + "/query", {"f": "json", "where": f"UPPER({fm['location']}) LIKE '{lit(num + ' ' + word)}%'", "outFields": "*", "returnGeometry": "false", "resultRecordCount": 50}, None)
        recs = [f.get("attributes") or {} for f in d.get("features") or []]
    elif spec.get("type") == "json":
        q = urllib.parse.quote
        d = fetch(str(spec["url"]).format(address=q(address), street=q(n["street"]), number=q(num), zip=q(n["zip"] or "")), None, spec.get("headers"))
        recs = _dig(d, spec.get("records_path")) if spec.get("records_path") else d
        recs = [r for r in (recs if isinstance(recs, list) else [recs]) if isinstance(r, dict)]
    else:
        raise ValueError(f"source type {spec.get('type')!r} cannot be searched live")
    out = []
    for r in recs:
        p = {k: str(_dig(r, fm[k]) if "." in str(fm.get(k, "")) else r.get(fm.get(k, ""), "") or "").strip() for k in KEYS if fm.get(k)}
        p = {k: p.get(k, "") for k in KEYS}
        m = addresses.normalize(p["location"] + " " + p["zip"])
        if not (m["street"] and addresses.compatible(m, n)):
            continue
        p["sale_date"], p["sale_price"], p["assessed"] = _date(p["sale_date"]), _num(re.sub(r"[$,]", "", p["sale_price"])), _num(re.sub(r"[$,]", "", p["assessed"]))
        p["owner"] = " / ".join(x for x in (p.pop("owner1"), p.pop("owner2")) if x)
        p["tax_year"] = p["tax_year"] or str(dt.date.today().year)
        out.append(p)
        if len(out) >= limit:
            break
    return out

def search(case_dir, spec, address, fetch=None, limit=5):
    """(parcels, {"source": where it came from, "built": date}) for one configured source, whatever its type. A file source whose index is not built raises FileNotFoundError."""
    if spec.get("type") in ("arcgis", "json"):
        return remote_lookup(spec, address, fetch, limit), {"source": spec.get("layer_url") or spec.get("url", ""), "built": dt.date.today().isoformat()}
    con = open_index(case_dir, spec["id"])
    if con is None:
        raise FileNotFoundError(spec["id"])
    try:
        return lookup_address(con, address, limit), {"source": info(con).get("source", ""), "built": info(con).get("built", "")[:10]}
    finally:
        con.close()

def freshness(case_dir, today=None):
    """[{id, county, type, built, age_days, stale, newer_file, note}] for each configured source: how old its index is (a source may set stale_days; default 90),
    and whether a newer file than the one indexed now exists. A live source (arcgis, json) is always current."""
    today = today or dt.date.today()
    out = []
    for sp in load_sources(case_dir):
        row = {"id": sp["id"], "county": sp.get("county", ""), "type": sp.get("type", "csv"), "built": "", "age_days": None, "stale": False, "newer_file": False, "note": ""}
        if row["type"] in ("arcgis", "json"):
            row["note"] = "searched live"; out.append(row); continue
        con = open_index(case_dir, sp["id"])
        if con is None:
            row["note"] = "index not built"; row["stale"] = True; out.append(row); continue
        try:
            meta = info(con)
        finally:
            con.close()
        row["built"] = meta.get("built", "")[:10]
        row["age_days"] = (today - dt.date.fromisoformat(row["built"])).days if row["built"] else None
        newest = find_source(case_dir, sp)
        row["newer_file"] = bool(newest and Path(newest).resolve() != Path(meta.get("source", "")).resolve())
        limit = int(sp.get("stale_days") or 90)
        row["stale"] = row["newer_file"] or (row["age_days"] is not None and row["age_days"] > limit)
        row["note"] = ("a newer file is available: rebuild the index" if row["newer_file"] else f"built {row['built']}, {row['age_days']} days ago" + (" (older than %d days: check for a newer list)" % limit if row["stale"] else ""))
        out.append(row)
    return out

def owned_by(case_dir, name, limit=25):
    """Parcels whose owner line contains every word of a name, in every file source that has an index: [{source, county, ...parcel}]. A lead only: a common name matches strangers."""
    out = []
    for sp in load_sources(case_dir):
        con = open_index(case_dir, sp["id"]) if sp.get("type", "csv") == "csv" else None
        if con is None:
            continue
        try:
            for p in lookup_owner(con, name, limit):
                out.append(dict(p, source=sp["id"], county=sp.get("county", "")))
        finally:
            con.close()
    return out[:limit]
