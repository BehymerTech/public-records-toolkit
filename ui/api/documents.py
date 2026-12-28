"""API for the Documents page: the case's reports, profiles and visualizations, and (group Tables) the CSV files loaded as searchable tables."""
import datetime, json, mimetypes
from ui.responses import Raw
from datastore import documents as _docs, tables as _tables
from . import _db

SORTS = {"title": "title COLLATE NOCASE", "group": "grp COLLATE NOCASE", "kind": "kind", "modified": "modified", "size": "size_bytes"}
MAX_RAW = 50 * 1024 * 1024
# a captured or generated page may run its own scripts, but cannot reach the network, this site, or other pages
HTML_CSP = "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:"

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        if _db.path(ctx).exists():
            for part in (_docs, _tables):                   # pick up files added or changed since the last look
                try:
                    part.refresh(lambda: _db.rw(ctx), ctx.case_dir)
                except Exception:
                    pass                                    # a failed refresh still lists what is already there
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0, "groups": {}}
        try:
            def on_disk(rel, what):
                p = ctx.case_dir / rel
                return (p.stat().st_size if what == "size" else datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()) if p.is_file() else (0 if what == "size" else "")
            con.create_function("on_disk", 2, on_disk)
            has = con.execute("SELECT 1 FROM sqlite_master WHERE name='data_tables'").fetchone()
            src = "SELECT id,path,title,grp,kind,size_bytes,modified,text,0 AS rows,'' AS loaded_at FROM documents" + (
                " UNION ALL SELECT 'tables/'||name, source_path, title, 'Tables', 'table', on_disk(source_path,'size'), on_disk(source_path,'date'), description, rows, loaded_at FROM data_tables" if has else "")
            where, args = [], []
            for k, col in (("group", "grp"), ("kind", "kind")):
                if q.get(k):
                    where.append(f"{col}=?"); args.append(q[k])
            if q.get("q"):
                inside = [f"tables/{n}" for n, cols in (con.execute("SELECT name, columns_json FROM data_tables").fetchall() if has else [])       # tables with a row that holds the words
                          if con.execute(f'SELECT 1 FROM "t_{n}" WHERE ' + " OR ".join(f'"{c["name"]}" LIKE ? ESCAPE \'\\\'' for c in json.loads(cols)) + " LIMIT 1", [_db.like(q["q"])] * len(json.loads(cols))).fetchone()]
                where.append("(title LIKE ? ESCAPE '\\' OR path LIKE ? ESCAPE '\\' OR text LIKE ? ESCAPE '\\'" + (f" OR id IN ({','.join('?' * len(inside))})" if inside else "") + ")")
                args += [_db.like(q["q"])] * 3 + inside
            w = "WHERE " + " AND ".join(where) if where else ""
            total = con.execute(f"SELECT COUNT(*) FROM ({src}) {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            rows = [dict(r) for r in con.execute(f"SELECT id,path,title,grp,kind,size_bytes,modified,rows,loaded_at FROM ({src}) {w} {_db.order_by(q, SORTS, 'modified DESC, title COLLATE NOCASE', 'title COLLATE NOCASE')} LIMIT ? OFFSET ?", args + [limit, offset])]
            for r in rows:
                r["stale"] = _tables.changed(ctx.case_dir, r["path"], r["loaded_at"]) if r["kind"] == "table" else ""
            groups = dict(con.execute(f"SELECT grp, COUNT(*) FROM ({src}) GROUP BY grp ORDER BY 2 DESC").fetchall())
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset, "groups": groups}
        finally:
            con.close()

    def detail(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = con.execute("SELECT id,path,title,grp,kind,size_bytes,modified,text FROM documents WHERE id=?", (m.group(1),)).fetchone()
            if r is None:
                return 404, {"error": "no such document"}
            d = dict(r)
            d["text"] = (d["text"] or "")[:400000] if d["kind"] in ("md", "text") else ""
            return 200, d
        finally:
            con.close()

    def raw(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = con.execute("SELECT path,kind FROM documents WHERE id=?", (m.group(1),)).fetchone()
        finally:
            con.close()
        if r is None:
            return 404, {"error": "no such document"}
        root = ctx.case_dir.resolve()
        p = (ctx.case_dir / r["path"]).resolve()
        if root not in p.parents or not p.is_file():
            return 404, {"error": "file not available"}
        if p.stat().st_size > MAX_RAW:
            return 413, {"error": "file too large to open here"}
        if r["kind"] == "html":
            return 200, Raw(p.read_bytes(), "text/html; charset=utf-8", {"Content-Security-Policy": HTML_CSP, "Content-Disposition": f'inline; filename="{p.name}"'})
        if r["kind"] in ("md", "text"):
            return 200, Raw(p.read_bytes(), "text/plain; charset=utf-8", {"Content-Security-Policy": "sandbox", "Content-Disposition": f'inline; filename="{p.name}"'})
        if p.suffix.lower() == ".svg":                                            # an SVG can carry script: show it as text
            return 200, Raw(p.read_bytes(), "text/plain; charset=utf-8", {"Content-Security-Policy": "sandbox", "Content-Disposition": f'inline; filename="{p.name}"'})
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        disp = "inline" if r["kind"] in ("pdf", "image") else "attachment"
        return 200, Raw(p.read_bytes(), ctype, {"Content-Security-Policy": "sandbox", "Content-Disposition": f'{disp}; filename="{p.name}"'})

    routes.add("GET", r"/api/documents", listing)
    routes.add("GET", r"/api/documents/([0-9a-f-]{36})", detail)
    routes.add("GET", r"/api/documents/([0-9a-f-]{36})/raw", raw)
