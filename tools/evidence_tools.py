#!/usr/bin/env python3
"""Check and export evidence items from the command line. Standard library only.
usage: evidence_tools.py verify <case_dir> [EV-NNNN ...]     re-hash the original files and compare with what was recorded when they were collected
       evidence_tools.py export <case_dir> EV-NNNN [out.zip]   write the custody bundle (originals, text, summary, generated manifest, source.json, chain-of-custody.md)
Older items (with manifest.csv) are checked against their manifest; newer ones against the database. Exit status 1 when anything does not match."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, layout, store

def main(argv):
    if len(argv) < 3 or argv[1] not in ("verify", "export"):
        print(__doc__); return 2
    case = Path(argv[2])
    con = store.connect(layout.db_path(case))
    try:
        if argv[1] == "export":
            if len(argv) < 4:
                print(__doc__); return 2
            data, name = ingest.export_bundle(con, case, argv[3])
            out = Path(argv[4] if len(argv) > 4 else name)
            out.write_bytes(data); print(f"wrote {out} ({len(data):,} bytes)"); return 0
        want = set(argv[3:])
        bad = 0
        for d in sorted(layout.evidence_items_dir(case).glob("EV-*")):
            if want and d.name[:7] not in want:
                continue
            problems = ingest.verify_manifest(d)
            if problems:
                bad += 1; print(f"{d.name[:7]}: " + "; ".join(problems))
        print("all items match" if not bad else f"{bad} item(s) with problems")
        return 1 if bad else 0
    finally:
        con.close()

if __name__ == "__main__":
    sys.exit(main(sys.argv))
