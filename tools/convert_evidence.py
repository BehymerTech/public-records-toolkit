#!/usr/bin/env python3
"""One-time conversion of older evidence items to the current format. Standard library only.

An older item keeps content.md, source.json, chain-of-custody.md, manifest.csv and text/ on disk beside its originals. The current format keeps only the originals on
disk and holds everything else in the database (see docs/contracts/evidence-item.md). For each older item this tool:
  1. checks the original files against the item's manifest;
  2. loads source.json (every field, including unknown ones), the old chain-of-custody text, content.md and the extracted text into the database;
  3. packs the files it is about to remove into one archive, <case>/datastore/legacy-evidence-files-<date>.zip, so nothing is lost;
  4. removes those files from the item folder, then re-reads the item to confirm the originals still match.
The case database is copied to datastore/case.db.pre-evidence-convert-<date> before the first change. Run with --dry-run to see what would happen.
Files the manifest lists that are not on disk are noted in the item's record, not a reason to stop. An original whose hash differs from the manifest means it changed after it
was collected: that item is skipped unless --include-changed is given (the manifest's hashes are then kept in the item's record).
usage: convert_evidence.py <case_dir> [EV-NNNN ...] [--dry-run] [--include-changed]"""
import csv, hashlib, json, re, shutil, sys, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest, layout, store

LEGACY = ("content.md", "source.json", "chain-of-custody.md", "manifest.csv")
TEXT_EXT = {".txt", ".md", ".csv", ".json", ".html", ".vtt"}

def sha_text(t):
    return hashlib.sha256(t.encode()).hexdigest()

def is_legacy(d):
    return any((d / n).exists() for n in ("manifest.csv", "source.json", "chain-of-custody.md"))

def read_manifest(d):
    """{listed name: sha256} from manifest.csv in whatever layout it uses: a header with file (or path) and sha256 columns, or sha256sum lines ('<hash> *<name>')."""
    mf = d / "manifest.csv"
    if not mf.is_file():
        return {}
    lines = [l for l in mf.read_text(errors="replace").splitlines() if l.strip()]
    out = {}
    head = [c.strip().lower() for c in next(csv.reader([lines[0]]))] if lines else []
    key = "file" if "file" in head else "path" if "path" in head else ""
    if key and "sha256" in head:
        fi, hi = head.index(key), head.index("sha256")
        for r in csv.reader(lines[1:]):
            if len(r) > max(fi, hi) and r[fi].strip():
                out[r[fi].strip()] = r[hi].strip().lower()
    else:
        for l in lines:
            m = re.match(r"^([0-9a-fA-F]{64}) [ *](.+)$", l)
            if m:
                out[m.group(2).strip()] = m.group(1).lower()
    return out

def check_originals(d):
    """Compare what the manifest lists with what is on disk. Files this tool replaces (the summary, source.json, the custody log, the manifest, text) are ignored.
    Returns (changed: names whose hash differs, missing: names listed but not found, listed: the manifest's hashes)."""
    listed = read_manifest(d)
    changed, missing = [], []
    for name, digest in listed.items():
        base = Path(name).name
        if base in LEGACY or name.startswith("text/") or base == "text_extract.txt":
            continue
        p = next((q for q in (d / name, d / "originals" / name, d / "originals" / base, d / base) if q.is_file()), None)
        if p is None:
            missing.append(name)
        elif ingest.sha256(p) != digest:
            changed.append(name)
    return changed, missing, listed

def plan(d):
    """(files to remove, text files to store, files that stay). Text is removed only when it reads back identically from the database."""
    remove, texts, keep = [], [], []
    for n in LEGACY:
        if (d / n).is_file():
            remove.append(d / n)
    for p in sorted((d / "text").rglob("*")) if (d / "text").is_dir() else []:
        if not p.is_file():
            continue
        try:
            body = p.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            keep.append(p); continue                                      # not plain UTF-8: leave the file rather than store a lossy copy
        if p.suffix.lower() not in TEXT_EXT or len(body.encode()) > ingest.TEXT_CAP:
            keep.append(p); continue
        texts.append((p, body)); remove.append(p)
    return remove, texts, keep

def convert_item(con, case, d, dry=False, archive=None, include_changed=False):
    ev = d.name[:7]
    changed, missing, listed = check_originals(d)
    if changed and not include_changed:
        return {"item": ev, "status": "skipped", "why": "changed since collected (hash differs from the manifest): " + ", ".join(changed)[:250]}
    remove, texts, keep = plan(d)
    out = {"item": ev, "status": "converted" if not dry else "would convert", "removes": len(remove), "text_files": len(texts), "kept_text": len(keep)}
    if dry:
        return out
    rel = d.relative_to(case).as_posix()
    # make sure the database knows the item as it is now (descriptive fields, summary, file rows)
    ingest.ingest_evidence(con, case, only={ev})
    sj = json.loads((d / "source.json").read_text()) if (d / "source.json").is_file() else {}
    cc = (d / "chain-of-custody.md").read_text(errors="replace") if (d / "chain-of-custody.md").is_file() else ""
    known = {"ev_id", "slug", "type", "source_tier", "url", "source", "collected", "sha256", "overall_status"}
    if not con.execute("SELECT 1 FROM evidence_events WHERE ev_id=? AND action='converted'", (ev,)).fetchone():
        ingest.add_event(con, ev, "converted", note="older item converted to the database format; its metadata files were archived and removed",
                         source_json_extra={k: v for k, v in sj.items() if k not in known}, previous_custody_log=cc, manifest_hashes=listed, changed_since_collected=changed, listed_but_not_found=missing)
    for p, body in texts:                                                 # exact stored text for each file that is about to go
        con.execute("UPDATE evidence_files SET text_md=?, size_bytes=?, sha256=?, role='text' WHERE ev_id=? AND path=?",
                    (body, len(body.encode()), sha_text(body), ev, p.relative_to(case).as_posix()))
    con.execute("DELETE FROM evidence_files WHERE ev_id=? AND role='metadata'", (ev,))
    con.commit()
    for p, body in texts:
        r = con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND path=?", (ev, p.relative_to(case).as_posix())).fetchone()
        if not r or r[0] != body:
            raise RuntimeError(f"{ev}: stored text of {p.name} does not match the file; nothing removed")
    c = con.execute("SELECT content_md FROM evidence WHERE ev_id=?", (ev,)).fetchone()
    if (d / "content.md").is_file() and (not c or c[0] != (d / "content.md").read_text()):
        raise RuntimeError(f"{ev}: stored summary does not match content.md; nothing removed")
    for p in remove:
        archive.write(p, f"{rel}/{p.relative_to(d).as_posix()}")
    for p in remove:
        p.unlink()
    for sub in sorted({p.parent for p in remove if p.parent != d}, reverse=True):
        try:
            sub.rmdir()
        except OSError:
            pass
    ingest.ingest_evidence(con, case, only={ev})
    after = ingest.verify_item(con, case, ev)
    if after:
        raise RuntimeError(f"{ev}: after conversion the originals do not verify: {after}")
    con.commit()
    return out

def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in argv
    if not args:
        print(__doc__); return 2
    case = Path(args[0]); want = set(args[1:])
    db = layout.db_path(case)
    con = store.connect(db)
    items = [d for d in sorted(layout.evidence_items_dir(case).glob("EV-*")) if d.is_dir() and is_legacy(d) and (not want or d.name[:7] in want)]
    if not items:
        print("no older evidence items to convert"); return 0
    archive = None
    if not dry:
        stamp = store.today()
        shutil.copy2(db, db.with_name(f"case.db.pre-evidence-convert-{stamp}"))
        archive = zipfile.ZipFile(db.parent / f"legacy-evidence-files-{stamp}.zip", "a", zipfile.ZIP_DEFLATED)
    results = []
    try:
        for d in items:
            try:
                results.append(convert_item(con, case, d, dry, archive, "--include-changed" in argv))
            except Exception as e:
                con.rollback(); results.append({"item": d.name[:7], "status": "failed", "why": str(e)[:300]})
    finally:
        if archive:
            archive.close()
        store.rebuild_search(con); con.close()
    n = lambda s: sum(r["status"] == s for r in results)
    for r in results:
        if r["status"] in ("skipped", "failed"):
            print(f"{r['item']}: {r['status']}: {r['why']}")
    print(f"{n('converted') + n('would convert')} item(s) {'would be ' if dry else ''}converted, {n('skipped')} skipped, {n('failed')} failed")
    return 1 if n("failed") else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
