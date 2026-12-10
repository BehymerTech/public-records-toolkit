#!/usr/bin/env python3
"""Bring an existing datastore up to the current name rules, then join people who differ only in formatting.

  python3 -m datastore.normalize <case folder> [--dry-run]

1. Every Person gets the normalized display name, the name as the source wrote it (raw_name) and a match key;
   alias facts of people are normalized too.
2. People with the same key whose raw names differ (case, punctuation, "Last, First" order) are the same written name, so
   they are joined unless the join is provably wrong (different official IDs or birth dates). Two people with identical raw
   names, or with the same key but conflicting identifiers, are left alone: that is genuine ambiguity, for a person to decide.
Every join is logged in `merges` and can be undone. Re-running is safe.
"""
import argparse, sys
from pathlib import Path

from . import layout, merge, store
from .names import normalize_name

def run(db, dry=False):
    con = store.connect(db)
    renamed = 0
    for eid, name, raw, key in con.execute("SELECT id,name,raw_name,name_key FROM entities WHERE type='Person'").fetchall():
        src = raw or name
        display, k = normalize_name(src)
        if not display:
            continue
        if (display, raw, k) != (name, src, key):
            renamed += 1
            if not dry:
                con.execute("UPDATE entities SET name=?, raw_name=?, name_key=? WHERE id=?", (display, src, k, eid))
    aliases = 0
    for fid, ent, val in con.execute("SELECT f.id,f.entity_id,f.value FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field='alias' AND e.type='Person'").fetchall():
        d = normalize_name(val)[0]
        if d and d != val:
            aliases += 1
            if not dry:
                try:
                    con.execute("UPDATE facts SET value=? WHERE id=?", (d, fid))
                except Exception:
                    con.execute("DELETE FROM facts WHERE id=?", (fid,))   # normalized alias already present
    if not dry:
        con.commit()
    joined = skipped = 0
    skipped_groups = []
    if not dry:
        for key, ids in merge.duplicate_groups(con):
            raws = {con.execute("SELECT raw_name FROM entities WHERE id=?", (i,)).fetchone()[0] for i in ids}
            # people whose written names are identical stay apart (true ambiguity); format variants of one name join
            by_raw = {}
            for i in ids:
                by_raw.setdefault(con.execute("SELECT raw_name FROM entities WHERE id=?", (i,)).fetchone()[0], []).append(i)
            variants = [v[0] for v in by_raw.values()]          # one representative per distinct written form
            if len(variants) < 2:
                skipped += 1; skipped_groups.append(key); continue
            keep = max(variants, key=lambda i: con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (i,)).fetchone()[0])
            for other in variants:
                if other == keep:
                    continue
                try:
                    merge.merge(con, keep, [other], how="format-variant")
                    joined += 1
                except merge.MergeError:
                    skipped += 1
    return {"renamed": renamed, "aliases_normalized": aliases, "joined": joined, "left_for_review": skipped}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("case"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print(run(layout.db_path(a.case), a.dry_run))
