#!/usr/bin/env python3
"""ArcGIS REST layer query connector. stdin: {"layer_url", "where"?|"address"?|"owner"?, "out_fields"?, "max_records"?, "fixture"?}; stdout: connector JSON.
Uses <layer_url>/query?f=json&returnGeometry=false with resultOffset paging (and <layer_url>?f=json once, to find the owner and
address fields for the shortcuts). Shape verified live 2026-12-10 against a public FeatureServer layer: {"fields": [...], "features":
[{"attributes": {...}}], "exceededTransferLimit": bool}; errors arrive as HTTP 200 with {"error": {"code", "message"}}.
Emits a parcel_owner fact on the Address when the layer has an address, owner and parcel id field. Standard library only."""
import datetime as dt, json, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
TIMEOUT, PAGE = 60, 500
OWNER_F = ("OWNER", "OWNER1", "OWNERNAME", "OWNER_NAME", "OWN_NAME", "OWNNAME", "TAXPAYER", "OWNER_1")
ADDR_F = ("SITEADDRESS", "SITE_ADDRESS", "SITEADDR", "SITUS", "SITUSADDRESS", "PROP_ADDR", "PROPADDR", "PROPERTY_ADDRESS", "FULLADDR", "FULL_ADDRESS", "ADDRESS", "LOCADDR", "ADDR")
PARCEL_F = ("PARCELID", "PARCEL_ID", "PARCELNO", "PARCEL", "PIN", "APN", "PARCEL_NUMBER", "PARCELNUMBER", "PID", "TAXID")
DROP_KEY = re.compile(r"(phone|e-?mail|ssn|(?<!year_of_)(?<!year of )birth(?![ _]?year)|dob)", re.I)
UNRESTRICTED = re.compile(r"^\s*\(?\s*(1\s*=\s*1|true|\*)\s*\)?\s*$", re.I)

def get(url, params):
    time.sleep(1.0)
    full = url + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"ArcGIS server answered HTTP {e.code} for {url}" + (" (this layer needs a login or token)" if e.code in (401, 403) else ""))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise SystemExit(f"ArcGIS request failed for {url}: {e}")
    if isinstance(d, dict) and d.get("error"):
        er = d["error"]
        raise SystemExit(f"ArcGIS error {er.get('code')}: {er.get('message')} {er.get('details') or ''}".strip())
    return d

def pick_field(names, wanted):
    up = {n.upper(): n for n in names}
    return next((up[w] for w in wanted if w in up), "")

def lit(s):
    return str(s).replace("'", "''")

def make_where(a, names):
    w = (a.get("where") or "").strip()
    if w and not UNRESTRICTED.match(w):
        return w
    parts = []
    for key, wanted, label in (("address", ADDR_F, "address"), ("owner", OWNER_F, "owner")):
        v = (a.get(key) or "").strip()
        if v:
            f = pick_field(names, wanted)
            if not f:
                raise SystemExit(f"the layer has no recognizable {label} field; use where with one of its field names")
            parts.append(f"UPPER({f}) LIKE '%{lit(v.upper())}%'")
    if not parts:
        raise SystemExit("refusing an unrestricted query: give where (not 1=1), address or owner so that a whole county is not downloaded")
    return " AND ".join(parts)

def collect(a):
    url = a["layer_url"].rstrip("/")
    meta = get(url, {"f": "json"})
    names = [f["name"] for f in meta.get("fields") or []]
    where = make_where(a, names)
    rows, offset, cap = [], 0, int(a["max_records"])
    fields, more = [], False
    while len(rows) < cap:
        d = get(url + "/query", {"where": where, "outFields": a["out_fields"], "returnGeometry": "false", "f": "json", "resultOffset": offset, "resultRecordCount": min(PAGE, cap - len(rows))})
        got = d.get("features") or []
        fields = d.get("fields") or fields
        rows += [g.get("attributes") or {} for g in got]
        offset += len(got)
        more = bool(d.get("exceededTransferLimit"))
        if not got or not more:
            break
    return {"layer_url": url, "layer_name": meta.get("name", ""), "where": where, "fields": fields or meta.get("fields") or [], "rows": rows, "more": more and len(rows) >= cap}

def cell(v):
    return str(v if v is not None else "").replace("|", "/").replace("\n", " ")[:80]

def build(c, a, collected):
    rows = [{k: v for k, v in r.items() if not DROP_KEY.search(k)} for r in c["rows"]]
    names = [f["name"] for f in c.get("fields") or []] or (list(rows[0]) if rows else [])
    cols = [n for n in names if not DROP_KEY.search(n)] or (list(rows[0]) if rows else [])
    shown = cols[:12]
    md = [f"# ArcGIS layer query: {c.get('layer_name') or c['layer_url']}", "",
          f"Source: {c['layer_url']} (public GIS service). Collected {collected}. Where: `{c['where']}`. {len(rows)} record(s)" + (" (stopped at max_records; more exist)" if c.get("more") else "") + ".", ""]
    if shown:
        md += ["| " + " | ".join(shown) + " |", "|" + "---|" * len(shown)] + ["| " + " | ".join(cell(r.get(k)) for k in shown) + " |" for r in rows[:50]]
        if len(cols) > len(shown) or len(rows) > 50:
            md.append(f"\n_Showing {len(shown)} of {len(cols)} columns and {min(50, len(rows))} of {len(rows)} rows; the JSON original has everything._")
    of, af, pf = pick_field(cols, OWNER_F), pick_field(cols, ADDR_F), pick_field(cols, PARCEL_F)
    facts = []
    if of and af and pf:
        for r in rows:
            addr, owner, pid = str(r.get(af) or "").strip(), str(r.get(of) or "").strip(), str(r.get(pf) or "").strip()
            if addr and owner:
                facts.append({"entity_type": "Address", "name": addr, "field": "parcel_owner", "value": owner, "record_ref": pid, "date": collected,
                              "note": f"Owner as shown in layer field {of}, parcel {pid} ({c.get('layer_name') or c['layer_url']})"})
    doc = {"evidence": {"title": f"ArcGIS query: {c.get('layer_name') or c['layer_url']}", "type": "document", "tier": "T1", "source_location": c["layer_url"], "collected": collected,
                        "content_md": "\n".join(md) + "\n",
                        "originals": [{"filename": "features.json", "text": json.dumps({"layer_url": c["layer_url"], "where": c["where"], "fields": c.get("fields"), "rows": rows}, indent=1, sort_keys=True)}]},
           "facts": facts}
    return doc

MAX_ADDRESSES = 25

def street_of(line):
    """The part of a typed address the layer's address field holds: before the first comma, without a trailing ZIP."""
    return re.sub(r"\s+\d{5}(-\d{4})?$", "", line.split(",")[0].strip())

def one(a, url):
    if a.get("fixture"):
        c = json.load(open(a["fixture"]))
        c["where"] = make_where(a, [f["name"] for f in c.get("fields") or []])
        c["layer_url"] = url
        return c
    return collect(a)

def main():
    a = json.load(sys.stdin)
    url = (a.get("layer_url") or "").strip()
    if not re.fullmatch(r"https://[^\s?#]+/\d+/?", url):
        raise SystemExit("layer_url must be an https URL ending in the layer id, such as https://gis.example.gov/arcgis/rest/services/Parcels/MapServer/0")
    a["layer_url"] = url
    a["out_fields"] = (a.get("out_fields") or "*").strip() or "*"
    a["max_records"] = max(1, min(int(a.get("max_records") or 200), 2000))
    today = dt.date.today().isoformat()
    lines = []
    for t in (a.get("addresses") or "").split("\n"):
        t = street_of(t)
        if t and t not in lines:
            lines.append(t)
    if not lines:
        print(json.dumps(build(one(a, url), a, today)))
        return
    if len(lines) > MAX_ADDRESSES:
        raise SystemExit(f"at most {MAX_ADDRESSES} addresses in one run (got {len(lines)})")
    docs = [build(one({**a, "address": t}, url), a, today) for t in lines]
    md = [f"# ArcGIS layer query: {len(lines)} addresses", "", f"Source: {url} (public GIS service). Collected {today}.", ""]
    for t, d in zip(lines, docs):
        body = d["evidence"]["content_md"].split("\n", 2)[2].strip()
        md += [f"## {t}", "", body, ""]
    originals = [{"filename": f"features-{n}.json", "text": d["evidence"]["originals"][0]["text"]} for n, d in enumerate(docs, 1)]
    print(json.dumps({"evidence": {**docs[0]["evidence"], "title": f"ArcGIS query: {len(lines)} addresses", "content_md": "\n".join(md) + "\n", "originals": originals},
                      "facts": [f for d in docs for f in d["facts"]]}))

if __name__ == "__main__":
    main()
