#!/usr/bin/env python3
"""Backup job. stdin: {"case_dir", "keep"?, "include"?, "dest"?}; stdout: a JSON summary (job connectors record no evidence).
Makes <dest>/backup-YYYYMMDD-HHMMSS/ holding case.db (SQLite online backup, then PRAGMA integrity_check on the copy) and copies of the
config, photos and, if asked, evidence and dropbox folders. The backup is built in a hidden .partial folder and renamed only when complete,
and older backups are pruned only after that. Only folders named backup-YYYYMMDD-HHMMSS inside dest are ever removed. Standard library only."""
import datetime as dt, json, os, re, shutil, sqlite3, sys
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

def copy_tree(src, dst, prev=None):
    """Copy src to dst. A file that is unchanged since the previous backup (same size and modified time as the copy made then) is hard-linked to
    that copy instead of copied again, so a nightly backup of a large, mostly unchanging evidence folder costs little time or space. The link is
    always to the previous BACKUP's file, never to the live case, so editing a file later cannot change any backup. Falls back to copying
    when linking is not possible (another disk, a file system without links)."""
    linked = copied = 0
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        t = dst / rel
        if p.is_dir() and not p.is_symlink():
            t.mkdir(parents=True, exist_ok=True)
        elif p.is_file() and not p.is_symlink():
            t.parent.mkdir(parents=True, exist_ok=True)
            old = prev / rel if prev else None
            st = p.stat()
            if old is not None and old.is_file() and old.stat().st_size == st.st_size and old.stat().st_mtime_ns == st.st_mtime_ns:
                try:
                    os.link(old, t); linked += 1; continue
                except OSError:
                    pass
            shutil.copy2(p, t); copied += 1
    dst.mkdir(parents=True, exist_ok=True)
    return linked, copied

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
    previous = sorted((p for p in root.iterdir() if p.is_dir() and NAME.match(p.name)), key=lambda p: p.name)
    prev = previous[-1] if previous else None
    linked = copied = 0
    try:
        backup_database(db, part / "case.db")
        for key in include:
            src = case / FOLDERS[key] if key in FOLDERS else None
            if src is not None and src.is_dir():
                l, c = copy_tree(src, part / key, prev / key if prev else None)
                linked += l; copied += c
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
    size = size_of(root / name)                                     # counts linked files in full; the disk holds them once
    print(json.dumps({"summary": f"{name}: {size / 1048576:.1f} MB; keeping {len(kept)} of {keep}" + (f"; removed {len(pruned)} older" if pruned else ""),
                      "path": str(root / name), "bytes": size, "files_copied": copied, "files_linked": linked, "kept": kept, "pruned": pruned, "verified": True}))

if __name__ == "__main__":
    main()
