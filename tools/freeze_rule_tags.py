#!/usr/bin/env python3
"""One-time: turn rule tags into ordinary (manual) tags and remove their rules. Standard library plus PyYAML.

A rule tag is computed from config/tags.yaml each time tags are refreshed. This keeps the tag and the people who carry it, but stops computing it: for each tag named,
  1. a manual tag with the new id and name is created (or an existing tag with that id is used), with the old tag's description, colour and importance;
  2. everyone who carries the old tag gets the new one, as a manual tag with the basis "moved from rule tag <old id>";
  3. the old tag, its rule and its assignments are removed from the database, and its entry is removed from <case>/config/tags.yaml (other entries and comments are untouched).
The database and tags.yaml are copied beside themselves first. Run with --dry-run to see the counts.
usage: freeze_rule_tags.py <case_dir> [--dry-run] [--prefix "Sweep: "] OLD_ID[=NEW_ID[:New label]] ...
       With --prefix, a label that starts with it loses it for the new name (and the new id is made from what is left), so Sweep: Teachers becomes Teachers."""
import re, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yaml
from datastore import layout, store, tags

def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def remove_rule(text, tag_id):
    """Drop the `- id: <tag_id>` entry (through the line before the next entry) from tags.yaml text, keeping everything else byte for byte."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if re.match(rf"^\s*-\s+id:\s*['\"]?{re.escape(tag_id)}['\"]?\s*$", l)), None)
    if start is None:
        return text, False
    indent = len(lines[start]) - len(lines[start].lstrip())
    end = start + 1
    while end < len(lines) and not (lines[end].strip() and (len(lines[end]) - len(lines[end].lstrip())) <= indent and (lines[end].lstrip().startswith(("- ", "#")) or not lines[end].startswith(" "))):
        end += 1
    return "".join(lines[:start] + lines[end:]), True

def main(argv):
    flags = {a for a in argv[1:] if a.startswith("--") and a != "--prefix"}
    rest, prefix, i = [], "", 1
    while i < len(argv):
        if argv[i] == "--prefix":
            prefix = argv[i + 1]; i += 2
        else:
            if not argv[i].startswith("--"): rest.append(argv[i])
            i += 1
    if len(rest) < 2:
        print(__doc__); return 2
    case, specs, dry = Path(rest[0]), rest[1:], "--dry-run" in flags
    db = layout.db_path(case); cfg = case / "config" / "tags.yaml"
    con = store.connect(db)
    plans = []
    for spec in specs:
        old, _, tail = spec.partition("=")
        new, _, label = tail.partition(":")
        row = con.execute("SELECT label, description, important, color, source FROM tag_defs WHERE id=?", (old,)).fetchone()
        if row is None:
            print(f"{old}: no such tag"); return 1
        if row[4] != "config":
            print(f"{old}: not a rule tag (source {row[4]})"); return 1
        label = label or (row[0][len(prefix):].strip() if prefix and row[0].startswith(prefix) else row[0])
        new = new or slug(label)
        if not tags.SLUG.match(new):
            print(f"{old}: new id {new!r} is not valid"); return 1
        n = con.execute("SELECT COUNT(*) FROM entity_tags WHERE tag_id=? AND source!='suppressed'", (old,)).fetchone()[0]
        plans.append((old, new, label, row, n))
    for old, new, label, row, n in plans:
        print(f"{old} -> {new} ({label!r}): {n} people")
    if dry:
        return 0
    stamp = store.today()
    shutil.copy2(db, db.with_name(f"case.db.pre-freeze-rule-tags-{stamp}"))
    text = cfg.read_text() if cfg.exists() else ""
    if cfg.exists():
        shutil.copy2(cfg, cfg.with_name(f"tags.yaml.pre-freeze-rule-tags-{stamp}"))
    for old, new, label, row, n in plans:
        if con.execute("SELECT 1 FROM tag_defs WHERE id=?", (new,)).fetchone() is None:
            tags.create_manual(con, new, label, row[1], bool(row[2]), row[3])
        for (eid,) in con.execute("SELECT entity_id FROM entity_tags WHERE tag_id=? AND source!='suppressed'", (old,)).fetchall():
            if not con.execute("SELECT 1 FROM entity_tags WHERE entity_id=? AND tag_id=?", (eid, new)).fetchone():
                con.execute("INSERT INTO entity_tags(entity_id,tag_id,source,basis,created) VALUES (?,?,'manual',?,?)", (eid, new, f"moved from rule tag {old}", stamp))
        con.execute("DELETE FROM entity_tags WHERE tag_id=?", (old,))
        con.execute("DELETE FROM tag_overrides WHERE tag_id=?", (old,))
        con.execute("DELETE FROM tag_defs WHERE id=?", (old,))
        text, found = remove_rule(text, old)
        if not found:
            print(f"{old}: no rule found in tags.yaml (already removed?)")
    if cfg.exists():
        yaml.safe_load(text)                                                    # the file must still parse before it is written
        cfg.write_text(text)
    con.commit(); con.close()
    print(f"done: {len(plans)} tag(s) converted; copies kept as case.db.pre-freeze-rule-tags-{stamp} and tags.yaml.pre-freeze-rule-tags-{stamp}")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
