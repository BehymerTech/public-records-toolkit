"""API for tags (quick filters and callouts on entities) and for the entity query language."""
from datastore import employment, query, store, tags
from . import _db

def run_apply(ctx):
    """Sync config/tags.yaml and recompute rule tags. Used by the UI button, after connector runs and by the scheduler."""
    con = store.connect(_db.path(ctx))
    try:
        out = employment.refresh_and_tag(con, ctx.case_dir)
        con.commit()
        return out
    finally:
        con.close()

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"tags": []}
        try:
            rows = [dict(r) for r in con.execute("""
                SELECT d.id, d.label, d.description, d.important, d.color, d.source,
                       (SELECT COUNT(*) FROM entity_tags t WHERE t.tag_id=d.id AND t.source!='suppressed') AS count,
                       EXISTS (SELECT 1 FROM tag_overrides o WHERE o.tag_id=d.id) AS edited
                FROM tag_defs d ORDER BY d.important DESC, d.position, d.label""")]
            for r in rows:
                r["important"] = bool(r["important"])
            return 200, {"tags": rows}
        finally:
            con.close()

    def create(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            try:
                tags.create_manual(con, str(b.get("id", "")).strip().lower(), str(b.get("label", "")), str(b.get("description", "")), b.get("important"), str(b.get("color", "")))
            except ValueError as e:
                con.rollback(); return 400, {"error": str(e)}
            con.commit()
            return 200, {"ok": True}
        finally:
            con.close()

    def update(ctx, m, body, q=None):
        b = body or {}
        con = store.connect(_db.path(ctx))
        try:
            r = con.execute("SELECT source FROM tag_defs WHERE id=?", (m.group(1),)).fetchone()
            if r is None:
                return 404, {"error": "no such tag"}
            if b.get("color", "") not in tags.COLORS:
                return 400, {"error": "unknown color"}
            if r[0] == "config":                           # a rule tag: what it matches stays in config/tags.yaml; its name, description, colour and importance can be changed here
                if b.get("reset"):
                    tags.reset_display(con, m.group(1))
                else:
                    try:
                        tags.set_display(con, m.group(1), b.get("label", ""), b.get("description", ""), b.get("important"), b.get("color", ""))
                    except ValueError as e:
                        return 400, {"error": str(e)}
                con.commit()
                return 200, {"ok": True}
            con.execute("UPDATE tag_defs SET label=?, description=?, important=?, color=? WHERE id=?",
                        (str(b.get("label", m.group(1)))[:60], str(b.get("description", ""))[:300], int(bool(b.get("important"))), b.get("color", ""), m.group(1)))
            con.commit()
            return 200, {"ok": True}
        finally:
            con.close()

    def delete(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            r = con.execute("SELECT source FROM tag_defs WHERE id=?", (m.group(1),)).fetchone()
            if r is None:
                return 404, {"error": "no such tag"}
            if r[0] == "config":
                return 400, {"error": "this tag is a rule in config/tags.yaml; remove the rule there (you can rename it or change its colour here)"}
            con.execute("DELETE FROM entity_tags WHERE tag_id=?", (m.group(1),))
            con.execute("DELETE FROM tag_defs WHERE id=?", (m.group(1),))
            con.commit()
            return 200, {"ok": True}
        finally:
            con.close()

    def apply_now(ctx, m, body, q=None):
        try:
            return 200, run_apply(ctx)
        except Exception as e:
            return 400, {"error": str(e)}

    def tag_entity(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            try:
                tags.add_manual(con, m.group(1), str((body or {}).get("tag", "")), str((body or {}).get("basis", "")))
            except LookupError as e:
                con.rollback(); return 404, {"error": str(e)}
            except ValueError as e:
                con.rollback(); return 400, {"error": str(e)}
            con.commit()
            return 200, {"ok": True}
        finally:
            con.close()

    def untag_entity(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            tags.remove(con, m.group(1), m.group(2))
            con.commit()
            return 200, {"ok": True}
        finally:
            con.close()

    def vocab(ctx, m, body, q=None):
        """What the query box can suggest: fields (fact fields with counts), tags, types, and the grammar help."""
        con = _db.ro(ctx)
        if con is None:
            return 200, {"fields": [], "tags": [], "types": list(query.TYPES.values())}
        try:
            fields = [{"name": r[0], "count": r[1]} for r in con.execute("SELECT field, COUNT(DISTINCT entity_id) c FROM facts GROUP BY field ORDER BY c DESC LIMIT 80")]
            return 200, {"fields": fields, "reserved": sorted(query.RESERVED), "types": list(query.TYPES.values()),
                         "tags": [r[0] for r in con.execute("SELECT id FROM tag_defs ORDER BY important DESC, position, label")]}
        finally:
            con.close()

    def check(ctx, m, body, q=None):
        try:
            query.compile((q or {}).get("q", ""))
            return 200, {"ok": True}
        except query.QueryError as e:
            return 200, {"ok": False, "error": e.msg, "pos": e.pos}

    ID = r"([0-9a-f-]{36})"
    routes.add("GET", r"/api/tags", listing)
    routes.add("POST", r"/api/tags", create)
    routes.add("POST", r"/api/tags/apply", apply_now)
    routes.add("PUT", r"/api/tags/([a-z0-9-]+)", update)
    routes.add("DELETE", r"/api/tags/([a-z0-9-]+)", delete)
    routes.add("POST", rf"/api/entities/{ID}/tags", tag_entity)
    routes.add("DELETE", rf"/api/entities/{ID}/tags/([a-z0-9-]+)", untag_entity)
    routes.add("GET", r"/api/query/vocabulary", vocab)
    routes.add("GET", r"/api/query/check", check)
