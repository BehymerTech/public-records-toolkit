#!/usr/bin/env python3
"""Backup job. stdin: {"case_dir", "keep"?, "include"?, "dest"?}; stdout: a JSON summary (job connectors record no evidence).
Makes <dest>/backup-YYYYMMDD-HHMMSS/ holding case.db (SQLite online backup, then PRAGMA integrity_check on the copy) and copies of the
config, photos and, if asked, evidence and dropbox folders. The backup is built in a hidden .partial folder and renamed only when complete,
and older backups are pruned only after that. Only folders named backup-YYYYMMDD-HHMMSS inside dest are ever removed. Standard library only."""
import datetime as dt, json, re, shutil, sqlite3, sys
from pathlib import Path

NAME = re.compile(r"^backup-\d{8}-\d{6}(-\d+)?$")
FOLDERS = {"config": "config", "photos": "photos", "evidence": "investigation/evidence", "dropbox": "dropbox"}
KNOWN = {"database", *FOLDERS}

def size_of(p):
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else p.stat().st_size

def destination(case, dest):
    d = Path(dest or "backups")
    d = (d if d.is_absolute() else case / d).resolve()
    for part in (case / "datastore", case / "config", case / "photos", case / "investigation"):
        if d == part.resolve() or part.resolve() in d.parents:
            raise SystemExit(f"the backup folder cannot be inside {part.name}/ (it would be copied into itself)")
    return d

def backup_database(src, dst):
    con = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    out = sqlite3.connect(dst)
    try:
        con.backup(out)
    finally:
        out.close(); con.close()
    chk = sqlite3.connect(dst)
    try:
        ok = chk.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        chk.close()
    if ok != "ok":
        raise SystemExit(f"the copy of the database failed its integrity check: {ok}")

def main():
    a = json.load(sys.stdin)
    case = Path(a["case_dir"]).resolve()
    keep = max(1, int(a.get("keep") or 3))
    include = [x.strip().lower() for x in str(a.get("include") or "database,config,photos").split(",") if x.strip()]
    bad = [x for x in include if x not in KNOWN]
    if bad or "database" not in include:
        raise SystemExit(f"include must list database and any of {', '.join(sorted(FOLDERS))}" + (f" (not understood: {', '.join(bad)})" if bad else ""))
    db = case / "datastore" / "case.db"
    if not db.is_file():
        raise SystemExit("there is no datastore/case.db to back up")
    root = destination(case, a.get("dest"))
    root.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    name, n = f"backup-{stamp}", 1
    while (root / name).exists():
        n += 1; name = f"backup-{stamp}-{n}"
    part = root / f".partial-{name}"
    if part.exists():
        shutil.rmtree(part)
    part.mkdir()
    try:
        backup_database(db, part / "case.db")
        for key in include:
            src = case / FOLDERS[key] if key in FOLDERS else None
            if src is not None and src.is_dir():
                shutil.copytree(src, part / key, symlinks=False)
        (part / "BACKUP.txt").write_text(f"Backup of {case.name} made {dt.datetime.now().isoformat(timespec='seconds')} (local time).\nIncludes: {', '.join(include)}.\n"
                                         "To restore the database: stop the web server, copy case.db over <case>/datastore/case.db, start it again.\n")
        part.rename(root / name)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    mine = sorted((p for p in root.iterdir() if p.is_dir() and NAME.match(p.name)), key=lambda p: p.name)
    pruned = []
    for old in mine[:-keep]:
        shutil.rmtree(old); pruned.append(old.name)
    kept = [p.name for p in mine[-keep:]]
    size = size_of(root / name)
    print(json.dumps({"summary": f"{name}: {size / 1048576:.1f} MB; keeping {len(kept)} of {keep}" + (f"; removed {len(pruned)} older" if pruned else ""),
                      "path": str(root / name), "bytes": size, "kept": kept, "pruned": pruned, "verified": True}))

if __name__ == "__main__":
    main()
