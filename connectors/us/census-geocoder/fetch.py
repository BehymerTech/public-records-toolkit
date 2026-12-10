#!/usr/bin/env python3
"""Census geocoder connector. stdin: {"addresses": "line\\nline", "fixture"?}; stdout: connector JSON.
Looks each address up in the US Census one-line geocoder (benchmark Public_AR_Current) and records, on the Address entity named exactly as given,
the standard form of the address, county, census tract and coordinates. A line the Bureau cannot match is listed and records nothing.
Standard library only."""
import datetime as dt, json, sys, time, urllib.parse, urllib.request

UA = "public-records-toolkit connector us-census-geocoder"
MAX_ADDRESSES = 25
URL = "https://geocoding.geo.census.gov/geocoder/geographies/onelineaddress?benchmark=Public_AR_Current&vintage=Current_Current&format=json&address="

def lookup(addr):
    time.sleep(1.0)
    req = urllib.request.Request(URL + urllib.parse.quote(addr), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def parse(resp):
    """The first match as {matched, lon, lat, county, tract}, or None."""
    ms = ((resp or {}).get("result") or {}).get("addressMatches") or []
    if not ms:
        return None
    m, g = ms[0], ms[0].get("geographies") or {}
    first = lambda k: (g.get(k) or [{}])[0]
    c = m.get("coordinates") or {}
    return {"matched": m.get("matchedAddress", ""), "lon": c.get("x"), "lat": c.get("y"),
            "county": first("Counties").get("NAME", ""), "tract": first("Census Tracts").get("NAME", ""), "geoid": first("Census Tracts").get("GEOID", "")}

def main():
    a = json.load(sys.stdin)
    lines = []
    for t in (a.get("addresses") or "").split("\n"):
        t = t.strip()
        if t and t not in lines:
            lines.append(t)
    if not lines:
        raise SystemExit("at least one address is required (one per line)")
    if len(lines) > MAX_ADDRESSES:
        raise SystemExit(f"at most {MAX_ADDRESSES} addresses in one run (got {len(lines)})")
    today = dt.date.today().isoformat()
    md = [f"# Census geocoder: {len(lines)} address(es)", "", f"Source: https://geocoding.geo.census.gov (US Census Bureau). Collected {today}.", "",
          "| address as given | standard form | county | census tract | lat, lon |", "|---|---|---|---|---|"]
    facts, raw = [], {}
    for addr in lines:
        try:
            resp = json.load(open(a["fixture"])) if a.get("fixture") else lookup(addr)
        except (OSError, ValueError) as e:                           # one failed lookup must not lose the others
            md.append(f"| {addr} | lookup failed: {str(e)[:80]} | | | |"); continue
        raw[addr] = resp
        m = parse(resp)
        if not m:
            md.append(f"| {addr} | no match | | | |"); continue
        coords = f"{m['lat']}, {m['lon']}" if m["lat"] is not None else ""
        md.append(f"| {addr} | {m['matched']} | {m['county']} | {m['tract']} | {coords} |")
        ref = m["geoid"] or m["matched"]
        for field, val in (("standard_address", m["matched"]), ("county", m["county"]), ("census_tract", m["tract"]), ("coordinates", coords)):
            if val:
                facts.append({"entity_type": "Address", "name": addr, "field": field, "value": val, "record_ref": ref, "date": today,
                              "note": "US Census geocoder match; the Bureau's address ranges agree with the text, which does not place anyone there"})
    print(json.dumps({"evidence": {"title": f"Census geocoder: {len(lines)} address(es)", "type": "records-api", "tier": "T1", "source_location": "https://geocoding.geo.census.gov/geocoder/",
                                   "collected": today, "content_md": "\n".join(md) + "\n",
                                   "originals": [{"filename": "geocoder-responses.json", "text": json.dumps(raw, indent=2, sort_keys=True)}]}, "facts": facts}))

if __name__ == "__main__":
    main()
