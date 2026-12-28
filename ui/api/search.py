"""API for the Search page: full-text search over evidence.

Two kinds of index are offered:
  * "datastore": built in. An FTS5 index over the evidence text stored in the datastore (kept current by ingest).
  * any FTS5 index you already have, listed in <case>/config/indexes.yaml, for example a large index of every file:

indexes:
  - id: all-files
    title: All collected files (OCR and text)
    path: investigation/index/evidence.sqlite     # relative to the case folder
    fts: fts                 # the FTS5 table
    content: chunks          # table the FTS5 table indexes (external content); its rowid is the FTS rowid
    text: text               # text column of the FTS table
    files: files             # table with one row per file
    file_key: file_id        # column of `content` that points at files.id
    ev: ev                   # columns of `files` to show: EV id, path, kind
    rel: rel
    kind: kind
    loc: loc                 # column of `content` giving the page or position of the chunk (optional)
"""
import re, sqlite3, time
import yaml

from . import _db
from .evidence import TIMED

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HI, LO = "\x02", "\x03"          # highlight markers inside snippets; the browser turns them into <mark>
TIMEOUT = 12.0
COUNT_CAP = 5000

def fts_query(text):
    """Turn what a person typed into a safe FTS5 query: words are ANDed, "quoted text" is a phrase, a trailing * is a prefix."""
    parts = []
    for tok in re.findall(r'"[^"]+"|\S+', text or ""):
        phrase = tok.startswith('"')
        words = re.findall(r"\w+", tok)
        if not words:
            continue
        if phrase and len(words) > 1:
            parts.append('"' + " ".join(words) + '"')
        else:
            parts.append('"' + words[0] + '"' + ("*" if tok.endswith("*") and not phrase else ""))
    return " ".join(parts)

def configured(ctx):
    p = ctx.case_dir / "config" / "indexes.yaml"
    out = []
    if not p.exists():
        return out
    for i in (yaml.safe_load(p.read_text()) or {}).get("indexes") or []:
        try:
            spec = {k: str(i[k]) for k in ("id", "title", "path", "fts", "content", "text", "files", "file_key", "ev", "rel", "kind") if k in i}
            spec["loc"] = str(i.get("loc", ""))
            need = {"id", "path", "fts", "content", "text", "files", "file_key", "ev", "rel", "kind"}
            if not need <= set(spec):
                continue
            if not re.match(r"^[a-z0-9][a-z0-9_-]{0,40}$", spec["id"]) or not all(IDENT.match(spec[k]) for k in need - {"id", "path"}) or (spec["loc"] and not IDENT.match(spec["loc"])):
                continue
            full = (ctx.case_dir / spec["path"]).resolve()
            if ctx.case_dir.resolve() not in full.parents or not full.exists():      # an index must live inside the case folder
                continue
            spec["full"], spec["title"] = full, spec.get("title") or spec["id"]
            out.append(spec)
        except (TypeError, KeyError):
            continue
    return out

def said_at(con, rowid, snip):
    """The time of the transcript line a hit is in ("1:05:12"), or "" when the text is not a recording's transcript."""
    head = con.execute("SELECT substr(text_md,1,2000) FROM evidence_files WHERE rowid=?", (rowid,)).fetchone()[0] or ""
    if not TIMED.search(head) or HI not in snip:
        return ""
    text = con.execute("SELECT text_md FROM evidence_files WHERE rowid=?", (rowid,)).fetchone()[0]
    body = snip.removeprefix(" … ").removesuffix(" … ")
    start = text.find(body.replace(HI, "").replace(LO, ""))
    if start < 0:
        return ""
    before = [m for m in TIMED.finditer(text, 0, start + body.index(HI))]
    return before[-1].group(0).strip("[] ") if before else ""

def register(routes, ctx):
    def specs():
        s = []
        if _db.path(ctx).exists():
            s.append({"id": "datastore", "title": "Stored evidence text", "builtin": True})
        return s + configured(ctx)

    def indexes(ctx, m, body, q=None):
        return 200, [{"id": s["id"], "title": s["title"]} for s in specs()]

    def run(con, sql, args):
        deadline = time.time() + TIMEOUT
        con.set_progress_handler(lambda: 1 if time.time() > deadline else 0, 200000)
        return con.execute(sql, args).fetchall()

    def search(ctx, m, body, q=None):
        q = q or {}
        found = {s["id"]: s for s in specs()}
        spec = found.get(q.get("index") or "datastore") or next(iter(found.values()), None)
        if spec is None:
            return 200, {"index": "", "rows": [], "total": 0, "note": "no search index in this case"}
        query = fts_query(q.get("q", ""))
        if not query:
            return 200, {"index": spec["id"], "rows": [], "total": 0}
        ev = q.get("ev", "").strip().upper()
        if ev and not re.match(r"^EV-\d{4}$", ev):
            return 400, {"error": "ev must look like EV-0001"}
        limit, offset = _db.intval(q.get("limit"), 25, 1, 100), _db.intval(q.get("offset"), 0, 0, 100000)
        try:
            if spec.get("builtin"):
                con = _db.ro(ctx)
                fts, frm = "evidence_fts", "evidence_fts JOIN evidence_files c ON c.rowid=evidence_fts.rowid"
                cols = f"c.ev_id AS ev, c.path AS rel, c.role AS kind, '' AS loc, snippet(evidence_fts, 0, '{HI}', '{LO}', ' … ', 28) AS snip, c.rowid AS row, c.id AS file"
                evcol = "c.ev_id"
            else:
                con = sqlite3.connect(f"file:{spec['full']}?mode=ro", uri=True)
                con.row_factory = sqlite3.Row
                s_ = spec
                loc = f"c.{s_['loc']}" if s_["loc"] else "''"
                frm = f"{s_['fts']} JOIN {s_['content']} c ON c.rowid={s_['fts']}.rowid JOIN {s_['files']} f ON f.id=c.{s_['file_key']}"
                cols = f"f.{s_['ev']} AS ev, f.{s_['rel']} AS rel, f.{s_['kind']} AS kind, {loc} AS loc, snippet({s_['fts']}, 0, '{HI}', '{LO}', ' … ', 28) AS snip"
                evcol, fts = f"f.{s_['ev']}", s_["fts"]
            where = f"{fts} MATCH ?" + (f" AND {evcol}=?" if ev else "")
            args = [query] + ([ev] if ev else [])
            try:
                rows = [dict(r) for r in run(con, f"SELECT {cols} FROM {frm} WHERE {where} ORDER BY rank LIMIT ? OFFSET ?", args + [limit, offset])]
                if spec.get("builtin"):
                    for r in rows:
                        r["at"] = said_at(con, r.pop("row"), r["snip"]) if r["kind"] == "text" else ""
                total = run(con, f"SELECT COUNT(*) FROM (SELECT 1 FROM {frm} WHERE {where} LIMIT {COUNT_CAP + 1})", args)[0][0]
            finally:
                con.close()
        except sqlite3.OperationalError as e:
            msg = "That search took too long; try more specific words." if "interrupted" in str(e) else "Could not run that search: " + str(e)
            return 400, {"error": msg}
        comments = []
        if spec.get("builtin") and not ev and offset == 0:            # comments, and the text read from images in them, are part of the case too
            from datastore import commentimg
            c = _db.ro(ctx)
            try:
                comments = commentimg.search(c, [w for w in re.findall(r"[^\s\"*()]+", q.get("q", "")) if w not in ("AND", "OR", "NOT", "NEAR")])
            finally:
                c.close()
        return 200, {"index": spec["id"], "rows": rows, "total": min(total, COUNT_CAP), "capped": total > COUNT_CAP, "limit": limit, "offset": offset, "query": query, "comments": comments}

    routes.add("GET", r"/api/search/indexes", indexes)
    routes.add("GET", r"/api/search", search)
