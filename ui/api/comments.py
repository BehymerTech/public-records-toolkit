"""API for comments: free-text notes attached to any record by type and id. Kept in their own table so they survive reloads."""
import re
from datastore import store
from . import _db
from .. import who

# type -> (table, id column). Evidence is addressed by its EV id.
TARGETS = {"entity": ("entities", "id"), "action": ("actions", "id"), "finding": ("findings", "id"), "claim": ("claims", "id"),
           "evidence": ("evidence", "ev_id"), "document": ("documents", "id"), "board_note": ("board_notes", "id"), "link": ("links", "id"), "table": ("data_tables", "name")}
MAX_BODY = 8000

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        t, i = q.get("type", ""), q.get("id", "")
        if t not in TARGETS or not i or len(i) > 64:
            return 400, {"error": "type and id are required"}
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            return 200, [dict(r) for r in con.execute("SELECT id, body, author, created, updated, kind FROM comments WHERE target_type=? AND target_id=? ORDER BY created, rowid", (t, i))]
        finally:
            con.close()

    def counts(ctx, m, body, q=None):
        t = (q or {}).get("type", "")
        if t not in TARGETS:
            return 400, {"error": "unknown type"}
        con = _db.ro(ctx)
        if con is None:
            return 200, {}
        try:
            return 200, dict(con.execute("SELECT target_id, COUNT(*) FROM comments WHERE target_type=? GROUP BY target_id", (t,)).fetchall())
        finally:
            con.close()

    def clean(b):
        text = str((b or {}).get("body", "")).strip()
        if not text or len(text) > MAX_BODY:
            return None
        return text

    def add(ctx, m, body, q=None):
        b = body or {}
        t, i, text = b.get("target_type"), str(b.get("target_id", "")), clean(b)
        if t not in TARGETS or not i:
            return 400, {"error": "unknown record type"}
        if text is None:
            return 400, {"error": f"a comment is required (up to {MAX_BODY} characters)"}
        con = store.connect(_db.path(ctx))
        try:
            table, col = TARGETS[t]
            if con.execute(f"SELECT 1 FROM {table} WHERE {col}=?", (i,)).fetchone() is None:
                return 404, {"error": "no such record"}
            cid, now = store.new_id(), store.today()
            con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created) VALUES (?,?,?,?,?,?)", (cid, t, i, text, who.name(str(b.get("author", ""))[:80]), now))
            if t == "action":
                from datastore import aiqueue
                aiqueue.comment_added(con, i, who.name())
            con.commit()
            return 200, {"id": cid}
        finally:
            con.close()

    def edit(ctx, m, body, q=None):
        text = clean(body)
        if text is None:
            return 400, {"error": f"a comment is required (up to {MAX_BODY} characters)"}
        con = store.connect(_db.path(ctx))
        try:
            n = con.execute("UPDATE comments SET body=?, updated=? WHERE id=?", (text, store.today(), m.group(1))).rowcount
            con.commit()
            return (200, {"id": m.group(1)}) if n else (404, {"error": "no such comment"})
        finally:
            con.close()

    def delete(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            n = con.execute("DELETE FROM comments WHERE id=?", (m.group(1),)).rowcount
            con.commit()
            return (200, {"deleted": n}) if n else (404, {"error": "no such comment"})
        finally:
            con.close()

    routes.add("GET", r"/api/comments", listing)
    routes.add("GET", r"/api/comments/counts", counts)
    routes.add("POST", r"/api/comments", add)
    routes.add("PUT", r"/api/comments/([0-9a-f-]{36})", edit)
    routes.add("DELETE", r"/api/comments/([0-9a-f-]{36})", delete)
