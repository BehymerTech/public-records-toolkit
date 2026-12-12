"""Other lists that can be searched by address: any CSV (or zip of one) where each row has a street address and a name. Standard library only.

An investigator describes each list in config/address-lookups.yaml:

    lookups:
      - id: irs-exempt-orgs
        label: Tax-exempt organizations registered at the address
        file: investigation/evidence/raw-collections/irs-eo-bmf-oh-*/eo_oh.csv     # newest match of the glob, relative to the case folder
        encoding: utf-8                                                             # default cp1252
        columns: {street: STREET, city: CITY, zip: ZIP, name: NAME}                 # the list's own headings (city and zip are optional; name may be a list of headings, joined with spaces)
        county: Montgomery                                                          # optional: the list covers this county only, so addresses elsewhere are not searched
        list_all: false                                                             # default true; false keeps names of people who are NOT in the case out of the evidence (a voter list)
        show: [EIN, ICO]                                                            # extra headings to print with a hit
        name_order: as_is                                                           # as_is (a business, or First Last) or last_first (a county's LAST FIRST MIDDLE)
        link_kind: registered organization at                                       # the label of the link proposed when a name here is already in the case

build() reads the list into datastore/address-lookup-<id>.db; hits(con, address) returns the rows at an address. The address workflow (addrflow.py) lists the hits in
its evidence and proposes a link only for a name that is already a record in the case, so a list of thousands of people never adds anyone by itself."""
import csv, datetime as dt, io, json, re, sqlite3, zipfile
from pathlib import Path
from . import addresses

SCHEMA = "CREATE TABLE IF NOT EXISTS rec (loc_key TEXT, zip TEXT, name TEXT, shown TEXT); CREATE INDEX IF NOT EXISTS ix_rec ON rec(loc_key); CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);"

def load(case_dir):
    p = Path(case_dir) / "config" / "address-lookups.yaml"
    if not p.exists():
        return []
    import yaml
    out = []
    for x in (yaml.safe_load(p.read_text()) or {}).get("lookups") or []:
        if isinstance(x, dict) and x.get("id") and isinstance(x.get("columns"), dict) and x["columns"].get("street") and x["columns"].get("name"):
            if isinstance(x["columns"]["name"], str):
                x["columns"] = dict(x["columns"], name=[x["columns"]["name"]])
            out.append({**x, "id": re.sub(r"[^a-z0-9-]+", "-", str(x["id"]).lower()).strip("-")})
    return out

def db_path(case_dir, lid):
    return Path(case_dir) / "datastore" / f"address-lookup-{lid}.db"

def newest(case_dir, spec):
    hits = sorted(Path(case_dir).glob(spec.get("file", "")), key=lambda p: (p.name, str(p))) if spec.get("file") else []
    return hits[-1] if hits else None

def build(case_dir, spec, source=None, log=lambda m: None):
    src = Path(source) if source else newest(case_dir, spec)
    if src is None or not src.exists():
        raise FileNotFoundError(f"no file matches {spec.get('file')}")
    dest = db_path(case_dir, spec["id"]); tmp = dest.with_suffix(".building"); tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp); con.executescript(SCHEMA)
    cols, enc, n = spec["columns"], spec.get("encoding") or "cp1252", 0
    zf = zipfile.ZipFile(src) if src.suffix.lower() == ".zip" else None
    with (zf.open(next(x for x in zf.namelist() if x.lower().endswith(".csv"))) if zf else open(src, "rb")) as raw:
        r = csv.reader(io.TextIOWrapper(raw, encoding=enc, errors="replace", newline=""))
        head = [h.strip() for h in next(r)]
        miss = [v for c, vs in cols.items() for v in (vs if isinstance(vs, list) else [vs]) if v not in head] + [v for v in spec.get("show") or [] if v not in head]
        if miss:
            raise ValueError(f"the list has no column(s) {', '.join(map(str, miss))}: check `columns` and `show` in address-lookups.yaml (it has {', '.join(head[:12])}…)")
        at = {h: i for i, h in enumerate(head)}
        g = lambda row, c: row[at[c]].strip() if c in at and at[c] < len(row) else ""
        batch = []
        for row in r:
            z = re.sub(r"\D", "", g(row, cols.get("zip", "")))[:5] if cols.get("zip") else ""
            k = addresses.normalize(g(row, cols["street"]) + (" " + z if z else ""))
            nm = " ".join(x for x in (g(row, c) for c in cols["name"]) if x)
            if not k["street"] or not nm:
                continue
            batch.append((k["street"], z, nm, json.dumps({c: g(row, c) for c in spec.get("show") or [] if g(row, c)})))
            if len(batch) >= 20000:
                con.executemany("INSERT INTO rec VALUES (?,?,?,?)", batch); n += len(batch); batch = []
        con.executemany("INSERT INTO rec VALUES (?,?,?,?)", batch); n += len(batch)
    con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [("source", str(src)), ("built", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")), ("rows", str(n))])
    con.commit(); con.close(); tmp.replace(dest)
    return {"rows": n, "source": str(src), "db": str(dest)}

def hits(case_dir, spec, address, limit=25):
    """[{name, shown}] for the rows at an address ([] when the index is not built or nothing is there). Street keys are equal and the ZIPs agree when both are known."""
    p = db_path(case_dir, spec["id"])
    if not p.exists():
        return []
    n = addresses.normalize(address)
    if not n["street"]:
        return []
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        return [{"name": r[0], "shown": json.loads(r[1] or "{}")} for r in con.execute("SELECT name, shown, zip FROM rec WHERE loc_key=? ORDER BY name LIMIT ?", (n["street"], limit * 3)).fetchall()
                if not n["zip"] or not r[2] or n["zip"] == r[2]][:limit]
    finally:
        con.close()
