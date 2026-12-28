"""Generic case-folder ingest. Standard library only.

Case folder layout (see docs/contracts/):
  evidence/items/EV-NNNN-slug/   evidence items
  people.csv                     name,state_id,role,evidence      (state_id may be empty)
  actions.csv                    ref,kind,title,sent,status,evidence
"""
import csv, datetime, hashlib, io, json, re, sqlite3, zipfile
from pathlib import Path
from . import findings, layout, store

TEXT_EXT = {".txt", ".md", ".csv", ".json", ".html", ".vtt"}
METADATA = {"source.json", "manifest.csv", "chain-of-custody.md"}
TEXT_CAP = 3_000_000

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def add_event(con, ev_id, action, **detail):
    """Append to an item's chain of custody (the evidence_events table). The caller commits."""
    con.execute("INSERT INTO evidence_events(id,ev_id,at,action,detail) VALUES (?,?,?,?,?)", (store.new_id(), ev_id, now(), action, json.dumps(detail, ensure_ascii=False, sort_keys=True)))

def case_of(item_dir):
    """The case folder an evidence item folder sits in (evidence/items/<item> or investigation/evidence/items/<item>)."""
    d = Path(item_dir).resolve()
    for up in (d.parents[2], d.parents[3]):
        if (up / "datastore").is_dir():
            return up
    return d.parents[2]

def verify_item(con, case_dir, ev_id):
    """Check an item's original files against the hashes recorded when they were collected. Returns a list of problems (empty: all match).
    Files recorded only in the database (the summary and the extracted text) have no copy on disk to check."""
    case_dir = Path(case_dir)
    problems = []
    rows = con.execute("SELECT path, sha256 FROM evidence_files WHERE ev_id=? AND role='original'", (ev_id,)).fetchall()
    if not rows:
        return []                                  # an item with no original file (for example a note): nothing on disk to check
    for path, digest in rows:
        p = case_dir / path
        if not p.is_file():
            problems.append(f"{path}: listed but missing")
        elif sha256(p) != digest:
            problems.append(f"{path}: hash mismatch")
    folder = con.execute("SELECT folder FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if folder and (case_dir / folder[0] / "originals").is_dir():
        listed = {Path(r[0]).name for r in rows}
        problems += [f"originals/{q.name}: not recorded" for q in (case_dir / folder[0] / "originals").iterdir() if q.is_file() and q.name not in listed]
    return problems

def verify_manifest(item_dir):
    """Return a list of problems with an evidence item folder. An older item (with manifest.csv) is checked against its manifest: hash mismatches,
    files missing, files not listed. A newer item (originals only; its record is in the database) is checked against the hashes in the database."""
    item_dir = Path(item_dir)
    mf = item_dir / "manifest.csv"
    if not mf.exists():
        case = case_of(item_dir)
        if (case / "datastore" / "case.db").exists():
            con = store.connect(case / "datastore" / "case.db")
            try:
                return verify_item(con, case, item_dir.name[:7])
            finally:
                con.close()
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

def record_evidence(con, case_dir, ev_id, folder, meta, content_md, texts, originals, **custody):
    """Record a newly collected item in the database. Nothing but the original files is kept on disk: the descriptive fields, the summary
    (content_md), the extracted text and the chain of custody live in the evidence, evidence_files and evidence_events tables.
    meta: type, tier, source_location, collected, status, sha256, slug.  texts: [{"filename", "text"}].  originals: file names inside <folder>/originals."""
    case_dir, folder = Path(case_dir), Path(folder)
    rel = folder.relative_to(case_dir).as_posix()
    title = next((re.sub(r"^#+\s*", "", l).strip() for l in content_md.split("\n") if l.startswith("#")), meta.get("slug", ""))
    con.execute("""INSERT INTO evidence(ev_id,slug,title,type,tier,source_location,collected,status,original_sha256,content_md,folder,updated)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ev_id) DO UPDATE SET title=excluded.title,tier=excluded.tier,source_location=excluded.source_location,content_md=excluded.content_md""",
                (ev_id, meta.get("slug", ""), title, meta.get("type", ""), meta.get("tier", ""), meta.get("source_location", ""), meta.get("collected", ""),
                 meta.get("status", "collected"), meta.get("sha256", ""), content_md, rel, store.today()))
    def put(path, role, ext, size, digest, text):
        con.execute("""INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256,text_md) VALUES (?,?,?,?,?,?,?,?)
                       ON CONFLICT(ev_id,path) DO UPDATE SET sha256=excluded.sha256,size_bytes=excluded.size_bytes,text_md=excluded.text_md""",
                    (store.new_id(), ev_id, path, role, ext, size, digest, text))
    for name in originals:
        p = folder / "originals" / name
        put(f"{rel}/originals/{name}", "original", p.suffix.lower(), p.stat().st_size, sha256(p), None)
    b = content_md.encode()
    put(f"{rel}/content.md", "content", ".md", len(b), hashlib.sha256(b).hexdigest(), content_md)
    for t in texts:
        b = t["text"].encode()
        put(f"{rel}/text/{t['filename']}", "text", Path(t["filename"]).suffix.lower(), len(b), hashlib.sha256(b).hexdigest(), t["text"] if len(b) <= TEXT_CAP else None)
    add_event(con, ev_id, "collected", files=sorted(originals), **custody)

def add_text(con, case_dir, ev_id, name, text, **custody):
    """Attach extracted text (for example from OCR) to an item, in the database only. The original is not touched."""
    row = con.execute("SELECT folder FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if row is None:
        raise LookupError(f"no such evidence item {ev_id}")
    b = text.encode()
    con.execute("""INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256,text_md) VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(ev_id,path) DO UPDATE SET sha256=excluded.sha256,size_bytes=excluded.size_bytes,text_md=excluded.text_md""",
                (store.new_id(), ev_id, f"{row[0]}/text/{name}", "text", Path(name).suffix.lower(), len(b), hashlib.sha256(b).hexdigest(), text))
    add_event(con, ev_id, "text-added", file=f"text/{name}", **custody)

class _rows:
    """A view of a connection whose rows can be read by column name, without changing the connection the caller passed in."""
    def __init__(self, con): self.con = con
    def execute(self, sql, args=()):
        cur = self.con.cursor(); cur.row_factory = sqlite3.Row
        return cur.execute(sql, args)
    def commit(self): self.con.commit()

def export_bundle(con, case_dir, ev_id):
    """A zip of everything about an item for handing over or archiving: the original files, the extracted text, the summary, and generated
    source.json, manifest.csv and chain-of-custody.md. Built on request; nothing extra is stored on disk."""
    case_dir = Path(case_dir)
    con = _rows(con)
    e = con.execute("SELECT * FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if e is None:
        raise LookupError(f"no such evidence item {ev_id}")
    base = e["folder"].rsplit("/", 1)[-1]
    files = con.execute("SELECT path, role, sha256, text_md FROM evidence_files WHERE ev_id=? ORDER BY path", (ev_id,)).fetchall()
    out = io.BytesIO()
    manifest = [["file", "sha256"]]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            rel = f["path"][len(e["folder"]) + 1:] if f["path"].startswith(e["folder"] + "/") else Path(f["path"]).name
            if f["role"] == "metadata":
                continue
            p = case_dir / f["path"]
            if p.is_file():
                z.write(p, f"{base}/{rel}")
            elif f["text_md"] is not None:
                z.writestr(f"{base}/{rel}", f["text_md"])
            else:
                continue
            manifest.append([rel, f["sha256"]])
        src = {"ev_id": ev_id, "slug": e["slug"], "type": e["type"], "source_tier": e["tier"], "url": e["source_location"], "collected": e["collected"], "sha256": e["original_sha256"], "overall_status": e["status"]}
        z.writestr(f"{base}/source.json", json.dumps(src, indent=1))
        ev = con.execute("SELECT at, action, detail FROM evidence_events WHERE ev_id=? ORDER BY at, rowid", (ev_id,)).fetchall()
        z.writestr(f"{base}/chain-of-custody.md", f"# Chain of custody: {ev_id}\n\n" + "".join(f"- {r['at']}  {r['action']}  {r['detail']}\n" for r in ev) + f"- {now()}  exported\n")
        buf = io.StringIO(); csv.writer(buf, lineterminator="\n").writerows(manifest); z.writestr(f"{base}/manifest.csv", buf.getvalue())
    add_event(con, ev_id, "exported")
    con.commit()
    return out.getvalue(), f"{base}-custody.zip"

def _ingest_originals_only(con, case_dir, d, evid, slug):
    rel = d.relative_to(case_dir).as_posix()
    if con.execute("SELECT 1 FROM evidence WHERE ev_id=?", (evid,)).fetchone() is None:        # a rebuilt database: only what is on disk is known
        con.execute("INSERT INTO evidence(ev_id,slug,title,folder,updated) VALUES (?,?,?,?,?)", (evid, slug, slug, rel, store.today()))
    for p in sorted((d / "originals").glob("*")) if (d / "originals").is_dir() else []:
        if p.is_file():
            con.execute("""INSERT INTO evidence_files(id,ev_id,path,role,ext,size_bytes,sha256) VALUES (?,?,?,?,?,?,?)
                           ON CONFLICT(ev_id,path) DO UPDATE SET sha256=excluded.sha256,size_bytes=excluded.size_bytes""",
                        (store.new_id(), evid, p.relative_to(case_dir).as_posix(), "original", p.suffix.lower(), p.stat().st_size, sha256(p)))

def fill_missing_text(con, case_dir):
    """Load into the database the text of every text or summary file that is on disk but whose stored text is empty (older items were
    registered with their extracted text, such as text_extract.txt, left only on disk, so searches and the AI pass never saw it). Only
    plain-text files up to TEXT_CAP are read; an original is never touched. Each item gets a 'text-loaded' entry in its chain of custody.
    Returns the EV IDs filled. The caller commits; the search index is rebuilt when anything changed."""
    case_dir = Path(case_dir)
    rows = con.execute("SELECT id, ev_id, path, ext FROM evidence_files WHERE role IN ('text','content') AND (text_md IS NULL OR text_md='')").fetchall()
    filled = []
    for fid, ev_id, path, ext in rows:
        p = case_dir / path
        if (ext or p.suffix.lower()) not in TEXT_EXT or not p.is_file() or not 0 < p.stat().st_size <= TEXT_CAP:
            continue
        text = p.read_text(errors="replace")
        if not text.strip():
            continue
        con.execute("UPDATE evidence_files SET text_md=?, size_bytes=?, sha256=? WHERE id=?", (text, p.stat().st_size, sha256(p), fid))
        add_event(con, ev_id, "text-loaded", file=p.name, source="file on disk", chars=len(text))
        filled.append(ev_id)
    if filled:
        store.rebuild_search(con)
    return sorted(set(filled))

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
        if not (d / "source.json").exists() and not (d / "manifest.csv").exists():
            _ingest_originals_only(con, case_dir, d, evid, slug)       # a newer item: the database holds its record; only the originals on disk are (re)hashed
            n += 1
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
    fill_missing_text(con, case_dir)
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
        out["findings"] = findings.import_csv(con, case_dir / "findings.csv")
    if (case_dir / "evidence-ledger.jsonl").exists():
        out["findings"] = out.get("findings", 0) + findings.import_ledger(con, case_dir / "evidence-ledger.jsonl")
    con.close()
    return out

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Build a datastore from a case folder")
    ap.add_argument("case_dir"); ap.add_argument("--db", default=None)
    a = ap.parse_args()
    print(build(a.case_dir, a.db or Path(a.case_dir) / "datastore" / "case.db"))
