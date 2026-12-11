#!/usr/bin/env python3
"""Merge the high-confidence duplicate groups in a case and leave the rest tagged `duplicate` for a person. Standard library only.

usage: merge_duplicates.py <case_dir> [--dry-run]
Only groups where every pair is high-confidence and merge.check finds no conflict are merged (see datastore/duplicates.py). The database is copied to
datastore/case.db.pre-duplicate-merge-<date> first, every merge is logged in the `merges` table and can be undone from the Entities page, and the duplicate tag is
recomputed afterwards. Prints what was merged and what was skipped, and why."""
import datetime as dt, json, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import duplicates, employment, store   # noqa: E402

def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        raise SystemExit(__doc__)
    case, dry = Path(args[0]), "--dry-run" in argv
    db = case / "datastore" / "case.db"
    if not dry:
        shutil.copy2(db, db.with_name(f"case.db.pre-duplicate-merge-{dt.date.today().isoformat()}"))
    con = store.connect(db)
    report = duplicates.merge_high(con, dry_run=dry)
    if not dry:
        employment.refresh_and_tag(con, case); con.commit()
    con.close()
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return report

if __name__ == "__main__":
    main(sys.argv[1:])
