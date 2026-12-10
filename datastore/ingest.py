"""Generic case-folder ingest. Standard library only.

Case folder layout (see docs/contracts/):
  evidence/items/EV-NNNN-slug/   evidence items
  people.csv                     name,state_id,role,evidence      (state_id may be empty)
  actions.csv                    ref,kind,title,sent,status,evidence
"""
import csv, hashlib, json, re
from pathlib import Path
from . import claims, layout, store

TEXT_EXT = {".txt", ".md", ".csv", ".json", ".html", ".vtt"}
METADATA = {"source.json", "manifest.csv", "chain-of-custody.md"}
TEXT_CAP = 3_000_000

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def verify_manifest(item_dir):
    """Return a list of problems: manifest hash mismatches, files missing, files not in the manifest."""
    item_dir = Path(item_dir)
    mf = item_dir / "manifest.csv"
    if not mf.exists():
        return ["manifest.csv missing"]
    listed = {}
    with open(mf, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            listed[r["file"]] = r["sha256"].lower()
    problems = []
    for rel, digest in listed.items():
        p = item_dir / rel
        if not p.exists():
            problems.append(f"{rel}: listed but missing")
        elif sha256(p) != digest:
            problems.append(f"{rel}: hash mismatch")
    for p in item_dir.rglob("*"):
        rel = p.relative_to(item_dir).as_posix()
        if p.is_file() and rel not in listed and rel != "manifest.csv":
            problems.append(f"{rel}: not in manifest")
    return problems

def ingest_evidence(con, case_dir, only=None):
    """Load evidence items into the evidence tables. `only` (a set of EV IDs such as {"EV-0304"}) limits the work to
    those items; without it every item is read and hashed, which is slow for a large workspace."""
    case_dir = Path(case_dir)
    n = 0
    for d in sorted(layout.evidence_items_dir(case_dir).glob("EV-*")):
        m = re.match(r"(EV-\d{4})-?(.*)", d.name)
        if not (d.is_dir() and m):
            continue
        evid, slug = m.groups()
        if only is not None and evid not in only:
            continue
        sj = json.loads((d / "source.json").read_text()) if (d / "source.json").exists() else {}
        content = (d / "content.md").read_text() if (d / "content.md").exists() else ""
        title = next((re.sub(r"^#+\s*", "", l).strip() for l in content.split("\n") if l.startswith("#")), slug)
        con.execute("""INSERT INTO evidence(ev_id,slug,title,type,tier,source_location,collected,status,original_sha256,content_md,folder,updated)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ev_id) DO UPDATE SET title=excluded.title,
                       tier=excluded.tier,source_location=excluded.source_location,content_md=excluded.content_md""",
                    (evid, slug, title, sj.get("type", ""), sj.get("source_tier", ""), sj.get("url") or sj.get("source", ""),
                     sj.get("collected", ""), sj.get("overall_status", ""), sj.get("sha256", ""), content,
                     d.relative_to(case_dir).as_posix(), store.today()))
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(d)
            ext = p.suffix.lower()
            if rel.as_posix() == "content.md":
                role = "content"
            elif rel.name in METADATA:
                role = "metadata"
            elif rel.parts[0] == "text":
                role = "text"
            else:
                role = "original"
            text = p.read_text(errors="replace") if role in ("text", "content") and ext in TEXT_EXT and p.stat().st_size <= TEXT_CAP else None
            con.execute("""INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256,text_md) VALUES (?,?,?,?,?,?,?,?)
                           ON CONFLICT(ev_id,path) DO UPDATE SET sha256=excluded.sha256,size_bytes=excluded.size_bytes,text_md=excluded.text_md""",
                        (store.new_id(), evid, p.relative_to(case_dir).as_posix(), role, ext, p.stat().st_size, sha256(p), text))
        n += 1
    con.commit()
    store.rebuild_search(con)
    return n

def ingest_people(con, case_dir, loaded_from="people.csv"):
    f = Path(case_dir) / "people.csv"
    n = 0
    with open(f, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        eid, basis = store.person(con, r["name"], r.get("state_id", ""), r.get("evidence", ""), "", loaded_from)
        if r.get("role"):
            store.add_fact(con, eid, "role", r["role"], evidence=r.get("evidence", ""), match_basis=basis, loaded_from=loaded_from)
        n += 1
    con.commit()
    return n

def ingest_actions(con, case_dir, loaded_from="actions.csv"):
    f = Path(case_dir) / "actions.csv"
    n = 0
    with open(f, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        con.execute("""INSERT INTO actions(id,ref,kind,title,sent_date,status,status_text,status_basis,source_evidence,updated,loaded_from)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(loaded_from,ref) DO UPDATE SET title=excluded.title,
                       status=CASE WHEN status_basis='manual' THEN status ELSE excluded.status END""",
                    (store.new_id(), r["ref"], r["kind"], r["title"], r.get("sent") or None, r["status"], r["status"], "heuristic",
                     r.get("evidence", ""), store.today(), loaded_from))
        n += 1
    con.commit()
    return n

def build(case_dir, db_path):
    con = store.connect(db_path)
    out = {"evidence": ingest_evidence(con, case_dir), "people": ingest_people(con, case_dir), "actions": ingest_actions(con, case_dir)}
    case_dir = Path(case_dir)
    if (case_dir / "findings.csv").exists():
        out["findings"] = claims.import_findings_csv(con, case_dir / "findings.csv")
    if (case_dir / "evidence-ledger.jsonl").exists():
        out["claims"] = claims.import_ledger(con, case_dir / "evidence-ledger.jsonl")
    con.close()
    return out

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Build a datastore from a case folder")
    ap.add_argument("case_dir"); ap.add_argument("--db", default=None)
    a = ap.parse_args()
    print(build(a.case_dir, a.db or Path(a.case_dir) / "datastore" / "case.db"))
