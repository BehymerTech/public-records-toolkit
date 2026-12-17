#!/usr/bin/env python3
"""Load CSV files into SQLite tables so they can be browsed and searched. Standard library only (PyYAML for the config file).

  python3 -m datastore.tables <case folder>        loads everything listed in <case>/config/tables.yaml

tables:
  - path: deliverables/sweep.csv           # relative to the case folder; a glob such as deliverables/*.csv loads each match
    name: sweep                            # optional; defaults to the file name (a glob always uses file names)
    title: Licensure sweep                 # optional
    description: What this table is        # optional
exclude:                                   # optional: files matching these patterns are not loaded, and a copy loaded earlier is dropped
  - deliverables/*-sweep*.csv              #   (for example lists whose data now lives in the case's own tables, such as staff sweeps)

Each file becomes table t_<name> with text columns (headers cleaned to lower_snake_case, duplicates numbered) and is listed in
data_tables. Reloading replaces the table, so it always matches the file. Columns whose values are almost all numbers are marked
numeric so they sort as numbers. Files over 50 MB are skipped.
"""
import argparse, csv, datetime, fnmatch, glob, json, re, sys
from pathlib import Path

from . import layout, store

MAX_BYTES = 50 * 1024 * 1024
NUM = re.compile(r"^[-+]?\$?\s?[\d,]*\.?\d+%?$")

def slug(s):
    s = re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")
    return s or "col"

def clean_headers(header):
    seen, out = {}, []
    for i, h in enumerate(header):
        base = slug(h) if (h or "").strip() else f"col_{i + 1}"
        if base[0].isdigit():
            base = "c_" + base
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(base if n == 0 else f"{base}_{n + 1}")
    return out

def load_csv(con, case_dir, rel_path, name=None, title="", description=""):
    case_dir = Path(case_dir)
    p = (case_dir / rel_path).resolve()
    if case_dir.resolve() not in p.parents or not p.is_file():
        raise ValueError(f"{rel_path}: not a file inside the case folder")
    if p.stat().st_size > MAX_BYTES:
        raise ValueError(f"{rel_path}: larger than {MAX_BYTES // 1048576} MB")
    name = slug(name or p.stem)
    csv.field_size_limit(10**7)
    with open(p, newline="", encoding="utf-8-sig", errors="replace") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            raise ValueError(f"{rel_path}: empty file")
        cols = clean_headers(header)
        rows = [(r + [""] * len(cols))[:len(cols)] for r in reader if any(c.strip() for c in r)]
    numeric = []
    for i in range(len(cols)):
        vals = [r[i].strip() for r in rows if r[i].strip()]
        numeric.append(bool(vals) and sum(1 for v in vals if NUM.match(v)) >= 0.95 * len(vals))
    table = f"t_{name}"
    con.execute(f'DROP TABLE IF EXISTS "{table}"')
    con.execute(f'CREATE TABLE "{table}" (' + ", ".join(f'"{c}" TEXT' for c in cols) + ")")
    con.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" * len(cols))})', rows)
    meta = [{"name": c, "label": (header[i] or c).strip(), "numeric": numeric[i]} for i, c in enumerate(cols)]
    con.execute("""INSERT INTO data_tables(name,title,description,source_path,rows,columns_json,loaded_at) VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(name) DO UPDATE SET title=excluded.title, description=excluded.description, source_path=excluded.source_path,
                   rows=excluded.rows, columns_json=excluded.columns_json, loaded_at=excluded.loaded_at""",
                (name, title or name.replace("_", " "), description, p.relative_to(case_dir.resolve()).as_posix(), len(rows), json.dumps(meta),
                 datetime.datetime.now().isoformat(timespec="seconds")))
    con.commit()
    return name, len(rows)

def load_config(con, case_dir):
    import yaml
    cfg = Path(case_dir) / "config" / "tables.yaml"
    done, problems = [], []
    if not cfg.exists():
        return done, problems
    doc = yaml.safe_load(cfg.read_text()) or {}
    skip = [str(x) for x in doc.get("exclude") or []]
    for entry in doc.get("tables") or []:
        pattern = str(entry.get("path", ""))
        matches = sorted(glob.glob(str(Path(case_dir) / pattern))) if any(c in pattern for c in "*?[") else [str(Path(case_dir) / pattern)]
        for m in matches:
            rel = Path(m).relative_to(Path(case_dir)).as_posix()
            if any(fnmatch.fnmatch(rel, x) for x in skip):
                continue
            try:
                done.append(load_csv(con, case_dir, rel, None if len(matches) > 1 else entry.get("name"), entry.get("title", ""), entry.get("description", "")))
            except (ValueError, OSError, csv.Error) as e:
                problems.append(f"{rel}: {e}")
    for name, src in con.execute("SELECT name, source_path FROM data_tables").fetchall():      # a file now excluded (its data moved into the case's own tables): drop the copy
        if any(fnmatch.fnmatch(src, x) for x in skip):
            con.execute(f'DROP TABLE IF EXISTS "t_{name}"')
            con.execute("DELETE FROM data_tables WHERE name=?", (name,))
    con.commit()
    return done, problems

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("case_dir")
    a = ap.parse_args()
    con = store.connect(layout.db_path(a.case_dir))
    done, problems = load_config(con, a.case_dir)
    print(f"loaded {len(done)} tables, {sum(n for _, n in done)} rows")
    for pr in problems:
        print("skipped:", pr, file=sys.stderr)
    sys.exit(1 if problems and not done else 0)
