#!/usr/bin/env python3
"""County parcel index (the auditor's tax roll, searchable). Standard library only.

  county_parcels.py CASE build [--source TAXROLL.zip]     read the newest tax roll in the case's raw collections into datastore/county-parcels.db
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
    ap.add_argument("case"); ap.add_argument("cmd", choices=["build", "address", "owner", "check"]); ap.add_argument("text", nargs="?")
    ap.add_argument("--source"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.cmd == "build":
        r = parcels.build(a.case, a.source, log=lambda m: print(m, file=sys.stderr) if m.endswith("000 parcels") and int(m.split()[0]) % 50000 == 0 else None)
        print(f"{r['rows']} parcels from {Path(r['source']).name} -> {r['db']}"); return 0
    con = parcels.open_index(a.case)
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
