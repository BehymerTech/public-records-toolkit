#!/usr/bin/env python3
"""County parcel index (the auditor's tax roll, searchable). Standard library only.

  county_parcels.py CASE build [--source-id ID] [--source FILE]   read a county's parcel list (see config/county-sources.yaml; without one, the newest TAXROLL zip in the
                                                           raw collections) into datastore/county-parcels[-ID].db
  county_parcels.py CASE library                          the known county sources and templates;  add LIBRARY-ID [--county --state --fips]  puts one in this case
  county_parcels.py CASE status                            how old each county index is, and whether a newer file is available
  county_parcels.py CASE build-lookup [--source-id ID]     index the other address lists in config/address-lookups.yaml
  county_parcels.py CASE address "100 Sample Ct"        who the roll says owns the parcel(s) at an address
  county_parcels.py CASE owner "Casey Roe"            parcels whose owner line has every word of the name
  county_parcels.py CASE check                             compare every Address in the case with the roll: owner on the roll vs what the case records

Rebuild after the auditor's file is refreshed (a new TAXROLL_<date>.zip in the raw collection)."""
import argparse, json, sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import parcels

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("case"); ap.add_argument("cmd", choices=["build", "address", "owner", "check", "library", "add", "status", "build-lookup"]); ap.add_argument("text", nargs="?")
    ap.add_argument("--source", help="parcel file to read (default: the source's `file` in config/county-sources.yaml)"); ap.add_argument("--source-id", default="", help="which county source in config/county-sources.yaml"); ap.add_argument("--json", action="store_true"); ap.add_argument("--county", default=""); ap.add_argument("--state", default=""); ap.add_argument("--fips", default="")
    a = ap.parse_args()
    if a.cmd == "library":
        from datastore import county_library
        for e in county_library.entries():
            print(f"{e['id']:<16} {'verified' if e['verified'] else 'template':<9} {e['type']:<7} {e['where']}")
        print("\nadd one to this case:  county_parcels.py CASE add LIBRARY-ID [--county Lucas --state OH --fips 39095]", file=sys.stderr); return 0
    if a.cmd == "add":
        from datastore import county_library
        try:
            print(county_library.add(a.case, a.text or "", a.county, a.state, a.fips))
        except ValueError as e:
            print(e, file=sys.stderr); return 2
        print("added to config/county-sources.yaml: fill in anything in <angle brackets>, put the file where `file` says, then run build", file=sys.stderr); return 0
    if a.cmd == "status":
        for r in parcels.freshness(a.case):
            print(f"{r['id']:<16} {r['type']:<7} {'STALE ' if r['stale'] else 'ok    '}{r['note']}")
        return 0
    if a.cmd == "build-lookup":
        from datastore import addrtables
        specs = [s for s in addrtables.load(a.case) if not a.source_id or s["id"] == a.source_id]
        if not specs:
            print("no matching list in config/address-lookups.yaml", file=sys.stderr); return 2
        for sp in specs:
            r = addrtables.build(a.case, sp); print(f"{sp['id']}: {r['rows']} rows from {Path(r['source']).name}")
        return 0
    if a.cmd == "build":
        spec = next((s for s in parcels.load_sources(a.case) if s["id"] == a.source_id), None) if a.source_id else (parcels.load_sources(a.case) or [None])[0]
        if a.source_id and spec is None:
            print(f"no source {a.source_id!r} in config/county-sources.yaml", file=sys.stderr); return 2
        r = parcels.build(a.case, a.source, spec=spec, log=lambda m: print(m, file=sys.stderr) if m.endswith("000 parcels") and int(m.split()[0]) % 50000 == 0 else None)
        print(f"{r['rows']} parcels from {Path(r['source']).name} -> {r['db']}"); return 0
    spec = next((s for s in parcels.load_sources(a.case) if s["id"] == a.source_id), None) if a.source_id else (parcels.load_sources(a.case) or [{}])[0]
    con = parcels.open_index(a.case, (spec or {}).get("id", ""))
    if con is None:
        print("no index yet: run  county_parcels.py CASE build", file=sys.stderr); return 1
    if a.cmd in ("address", "owner"):
        if not a.text:
            print("give the address or name to look up", file=sys.stderr); return 2
        rows = (parcels.lookup_address if a.cmd == "address" else parcels.lookup_owner)(con, a.text)
        print(json.dumps(rows, indent=1) if a.json else "\n".join(parcels.describe(p) for p in rows) or "no match")
        return 0
    case = sqlite3.connect(f"file:{Path(a.case) / 'datastore' / 'case.db'}?mode=ro", uri=True)
    rows = parcels.compare_case(case, con)
    if a.json:
        print(json.dumps(rows, indent=1)); return 0
    for r in rows:
        flag = {True: "agrees", False: "DIFFERS", None: "no owner recorded"}[r["agrees"]]
        print(f"{r['address']}: roll says {' / '.join(r['county_owner'])}; case {', '.join(r['recorded_owner']) or '-'} ({flag})")
    print(f"{len(rows)} case addresses are on the roll; {sum(r['agrees'] is False for r in rows)} differ", file=sys.stderr)
    return 0

if __name__ == "__main__":
    sys.exit(main())
