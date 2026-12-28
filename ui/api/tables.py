"""API for the CSV files loaded as data tables: browse and search one. They are listed on the Documents page (ui/api/documents.py)."""
import json, re
from datastore import tables
from . import _db

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE name='data_tables'").fetchone():
                return 200, []
            return 200, [dict(r) | {"columns": json.loads(r["columns_json"])} for r in con.execute(
                "SELECT name,title,description,source_path,rows,loaded_at,columns_json FROM data_tables ORDER BY title COLLATE NOCASE")]
        finally:
            con.close()

    def browse(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            meta = con.execute("SELECT name,title,description,source_path,rows,loaded_at,columns_json FROM data_tables WHERE name=?", (m.group(1),)).fetchone() \
                if con.execute("SELECT 1 FROM sqlite_master WHERE name='data_tables'").fetchone() else None
            if meta is None:
                return 404, {"error": "no such table"}
            cols = json.loads(meta["columns_json"])
            names = [c["name"] for c in cols]
            table = f't_{meta["name"]}'
            where, args = "", []
            if q.get("q"):
                where = "WHERE " + " OR ".join(f'"{c}" LIKE ? ESCAPE \'\\\'' for c in names)
                args = [_db.like(q["q"])] * len(names)
            total = con.execute(f'SELECT COUNT(*) FROM "{table}" {where}', args).fetchone()[0]
            order = ""
            if q.get("sort") in names:
                c = next(x for x in cols if x["name"] == q["sort"])
                expr = f"CAST(REPLACE(REPLACE(REPLACE(\"{c['name']}\",'$',''),',',''),'%','') AS REAL)" if c["numeric"] else f'"{c["name"]}" COLLATE NOCASE'
                order = f'ORDER BY ("{c["name"]}"=\'\'), {expr} {"DESC" if q.get("dir") == "desc" else "ASC"}, rowid'
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            rows = [list(r) for r in con.execute(f'SELECT {",".join(chr(34) + c + chr(34) for c in names)} FROM "{table}" {where} {order or "ORDER BY rowid"} LIMIT ? OFFSET ?', args + [limit, offset])]
            return 200, {"name": meta["name"], "title": meta["title"], "description": meta["description"], "source_path": meta["source_path"],
                         "loaded_at": meta["loaded_at"], "stale": tables.changed(ctx.case_dir, meta["source_path"], meta["loaded_at"]),
                         "columns": cols, "rows": rows, "total": total, "limit": limit, "offset": offset}
        finally:
            con.close()

    routes.add("GET", r"/api/tables", listing)
    routes.add("GET", r"/api/tables/([a-z0-9_]+)", browse)
