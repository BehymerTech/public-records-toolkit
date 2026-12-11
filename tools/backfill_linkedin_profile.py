#!/usr/bin/env python3
"""Read LinkedIn profile captures that are already evidence and load their facts onto the evidence item they came from. Standard library only.

usage: backfill_linkedin_profile.py <case_dir> [EV-NNNN ...] [--dry-run]
For each evidence item whose original is named like a LinkedIn capture (linkedin.com_in_<name>-<id>...) and that has OCR text, runs the same
profile reader the pipeline uses (connectors/tools/linkedin-profile) and the same fact builder (connectors/tools/file-evidence), then adds the
facts to the case database with the item's own EV id as the source. Idempotent: a fact already present is not added twice. The database is
copied to datastore/case.db.pre-linkedin-backfill-<date> before the first change."""
import datetime as dt, json, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "connectors" / "tools" / "linkedin-profile"))
import fetch as profile                       # noqa: E402
from datastore import aiqueue, store           # noqa: E402

def candidates(case, only):
    for d in sorted((Path(case) / "investigation" / "evidence" / "items").glob("EV-*")):
        ev = d.name.split("-")[0] + "-" + d.name.split("-")[1]
        if only and ev not in only:
            continue
        for o in sorted((d / "originals").glob("*")) if (d / "originals").is_dir() else []:
            if (profile.slug_name(o.name)[0] or o.suffix.lower() == ".wacz") and (d / "text").is_dir() and list((d / "text").glob("*.txt")):
                yield ev, d, o

def facts_for(d, original):
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted((d / "text").glob("*.txt")))
    profs = profile.profiles_in(text, original.name)
    if not profs:
        return None, []
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "linkedin_profile.json").write_text(json.dumps({"profiles": profs}))
        p = subprocess.run([sys.executable, "fetch.py"], cwd=ROOT / "connectors" / "tools" / "file-evidence", capture_output=True, text=True,
                           input=json.dumps({"file": str(original), "work_dir": t, "provided_by": "backfill"}))
        if p.returncode:
            raise SystemExit(p.stderr)
        return profs, json.loads(p.stdout)["facts"]

def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    dry = "--dry-run" in argv
    if not args:
        raise SystemExit(__doc__)
    case, only = Path(args[0]), set(args[1:])
    db = case / "datastore" / "case.db"
    work = [(ev, d, o, *facts_for(d, o)) for ev, d, o in candidates(case, only)]
    work = [w for w in work if w[3]]
    if dry or not work:
        for ev, d, o, prof, facts in work:
            print(f"{ev}: {', '.join(x['name'] for x in prof)}: {len(facts)} fact(s)", *[f"  {f['field']}: {f['value']}" for f in facts], sep="\n")
        return len(work)
    shutil.copy2(db, db.with_name(f"case.db.pre-linkedin-backfill-{dt.date.today().isoformat()}"))
    con = store.connect(db)
    added = 0
    for ev, d, o, prof, facts in work:
        for f in facts:
            eid, basis = store.person(con, f["name"], "", ev, "", "backfill:tool-linkedin-profile")
            before = con.total_changes
            store.add_fact(con, eid, f["field"], f["value"], note=f["note"], date=f.get("date"), evidence=ev, tier="T3", record_ref=f.get("record_ref", ""),
                           match_basis=basis, loaded_from="backfill:tool-linkedin-profile")
            added += con.total_changes > before
            if basis == "name-only-new":
                aiqueue.confirm_identity(con, eid, ev)
        print(f"{ev}: {', '.join(x['name'] for x in prof)}: {len(facts)} fact(s) read")
    con.commit(); con.close()
    print(f"{added} new fact(s) added")
    return added

if __name__ == "__main__":
    main(sys.argv[1:])
