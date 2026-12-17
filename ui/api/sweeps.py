"""API for Workflows > Sweeps (datastore/sweeps.py): sweeps and their people, the roster upload, a person's identity and review, the name variants and
role rules, the CSV export, and the watch (a saved, scheduled run of the staff-sweep job). Runs themselves start through /api/runs."""
import json, re
from datastore import store, sweeps
from runner import config
from . import _db
from .. import who
from ..responses import Raw

JOB = "tool-staff-sweep"
SORTS = {"name": "m.last COLLATE NOCASE, m.first COLLATE NOCASE", "title": "m.title COLLATE NOCASE", "location": "m.location COLLATE NOCASE",
         "match": "m.match", "flag": "(m.flag IN ('','ok')), m.flag", "review": "m.review_status", "checked": "COALESCE(m.checked,'')"}

def _ready(con):
    return con is not None and con.execute("SELECT 1 FROM sqlite_master WHERE name='sweeps'").fetchone()

def _watch(ctx, name):
    try:
        c = config.load(ctx.case_dir, f"sweep-{name}")
        return c["schedule"] if c["connector"] == JOB else ""
    except (FileNotFoundError, config.ConfigError):
        return ""

def register(routes, ctx):
    def rw(fn):
        """Run fn(con) on a writable connection; ValueError becomes a 400 and nothing is kept."""
        con = store.connect(_db.path(ctx))
        try:
            try:
                out = fn(con)
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            return 200, out
        finally:
            if con is not None:
                con.close()

    def listing(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            if not _ready(con):
                return 200, []
            out = []
            for r in con.execute("SELECT s.*, a.ref AS task_ref FROM sweeps s LEFT JOIN actions a ON a.id=s.action_id ORDER BY s.created DESC"):
                d = dict(r)
                out.append(d | {"counts": sweeps.counts(con, d["id"]), "watch": _watch(ctx, d["name"])})
            return 200, out
        finally:
            if con is not None:
                con.close()

    def create(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: {"id": sweeps.create(con, str(b.get("name", "")), str(b.get("title", "")), str(b.get("description", "")),
                                                   str(b.get("title_filter", "")), str(b.get("exclude_filter", "")), actor=who.name())})

    def detail(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        try:
            if not _ready(con):
                return 404, {"error": "no such sweep"}
            s = sweeps.get(con, m.group(1))
            if s is None:
                return 404, {"error": "no such sweep"}
            where, args = ["m.sweep_id=?"], [s["id"]]
            if q.get("match") in sweeps.MATCHES:
                where.append("m.match=?"); args.append(q["match"])
            if q.get("flag") == "flagged":
                where.append("m.flag NOT IN ('','ok')")
            elif q.get("flag") in sweeps.FLAGS:
                where.append("(','||m.flag||',') LIKE ?"); args.append(f"%,{q['flag']},%")
            if q.get("review") == "none":
                where.append("m.review_status=''")
            elif q.get("review") in sweeps.REVIEWS:
                where.append("m.review_status=?"); args.append(q["review"])
            if q.get("q"):
                where.append("(m.last||', '||m.first||' '||m.title||' '||m.location||' '||m.state_id||' '||m.review_note) LIKE ? ESCAPE '\\'"); args.append(_db.like(q["q"]))
            w = " AND ".join(where)
            order = SORTS.get(q.get("sort"), SORTS["name"])
            if q.get("dir") == "desc":
                order = ", ".join(p + " DESC" for p in order.split(", "))
            limit, offset = _db.intval(q.get("limit"), 50, 1, 500), _db.intval(q.get("offset"), 0, 0, 10**9)
            total = con.execute(f"SELECT COUNT(*) FROM sweep_members m WHERE {w}", args).fetchone()[0]
            rows = [dict(r) for r in con.execute(f"""SELECT m.id,m.last,m.first,m.title,m.location,m.roster_name,m.entity_id,m.state_id,m.match,m.match_basis,m.match_manual,
                       m.flag,m.flag_detail,m.summary,m.review_status,m.review_note,m.checked FROM sweep_members m WHERE {w} ORDER BY {order}, m.last, m.first LIMIT ? OFFSET ?""",
                                                 args + [limit, offset])]
            task = con.execute("SELECT ref FROM actions WHERE id=?", (s["action_id"],)).fetchone() if s["action_id"] else None
            return 200, {"sweep": s | {"task_ref": task[0] if task else "", "watch": _watch(ctx, s["name"])}, "counts": sweeps.counts(con, s["id"]),
                         "members": rows, "total": total, "limit": limit, "offset": offset}
        finally:
            if con is not None:
                con.close()

    def update(ctx, m, body, q=None):
        b = body or {}
        def go(con):
            s = sweeps.get(con, m.group(1))
            if s is None:
                raise ValueError("no such sweep")
            vals = {k: str(b[k]) for k in ("title", "description", "title_filter", "exclude_filter") if k in b}
            for k in ("title_filter", "exclude_filter"):
                if k in vals:
                    sweeps._check_regex(vals[k])
            for k, v in vals.items():
                con.execute(f"UPDATE sweeps SET {k}=?, updated=? WHERE id=?", (v, sweeps.now(), s["id"]))
            return {"ok": True}
        return rw(go)

    def roster(ctx, m, body, q=None):
        if not isinstance(body, dict) or not body.get("raw"):
            return 400, {"error": "send the roster file as the request body"}
        name = (q or {}).get("name", "")
        def go(con):
            s = sweeps.get(con, m.group(1))
            if s is None:
                raise ValueError("no such sweep")
            if (q or {}).get("mode") == "results":
                return sweeps.import_results(con, s["id"], body["raw"], who.name())
            return sweeps.add_members(con, s["id"], sweeps.parse_roster(body["raw"], name), who.name())
        return rw(go)

    def export(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            s = sweeps.get(con, m.group(1)) if _ready(con) else None
            if s is None:
                return 404, {"error": "no such sweep"}
            return 200, Raw(sweeps.export_csv(con, s["id"]).encode(), "text/csv; charset=utf-8", {"Content-Disposition": f'attachment; filename="sweep-{s["name"]}.csv"'})
        finally:
            if con is not None:
                con.close()

    def watch(ctx, m, body, q=None):
        sched = str((body or {}).get("schedule", "manual"))
        con = _db.ro(ctx)
        try:
            s = sweeps.get(con, m.group(1)) if _ready(con) else None
        finally:
            if con is not None:
                con.close()
        if s is None:
            return 404, {"error": "no such sweep"}
        try:
            c = config.save(ctx.case_dir, config.discover(ctx.connectors_dir), f"sweep-{s['name']}", JOB, {"sweep": s["name"]}, sched)
        except config.ConfigError as e:
            return 400, {"error": str(e)}
        return 200, {"watch": c["schedule"], "config": c["name"]}

    def member(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            r = con.execute("SELECT m.*, s.name AS sweep_name, e.name AS entity_name FROM sweep_members m JOIN sweeps s ON s.id=m.sweep_id LEFT JOIN entities e ON e.id=m.entity_id WHERE m.id=?",
                            (m.group(1),)).fetchone() if _ready(con) else None
            if r is None:
                return 404, {"error": "no such person in a sweep"}
            d = dict(r)
            d["candidates"] = json.loads(d["candidates"]) if d["candidates"] else []
            d["extra"] = json.loads(d["extra"]) if d["extra"] else {}
            d["events"] = [dict(e) for e in con.execute("SELECT at, kind, text, actor FROM sweep_events WHERE member_id=? ORDER BY id DESC", (m.group(1),))]
            return 200, d
        finally:
            if con is not None:
                con.close()

    def set_match(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: sweeps.set_match(con, m.group(1), str(b.get("state_id", "")), str(b.get("match", "matched")), str(b.get("note", "")), who.name()) or {"ok": True})

    def set_review(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: sweeps.review(con, m.group(1), str(b.get("status", "")), str(b.get("note", "")), who.name()) or {"ok": True})

    def lists(ctx, m, body, q=None):
        con = _db.ro(ctx)
        try:
            if not _ready(con):
                return 200, {"variants": [], "rules": [], "default_rules": len(sweeps.DEFAULT_RULES)}
            return 200, {"variants": [dict(r) for r in con.execute("SELECT alias, canonical, note, created FROM name_variants ORDER BY canonical COLLATE NOCASE")],
                         "rules": sweeps.rules(con) or [{"id": None, "title_pattern": t, "credential_pattern": c, "note": n} for t, c, n in sweeps.DEFAULT_RULES]}
        finally:
            if con is not None:
                con.close()

    def variant_put(ctx, m, body, q=None):
        b = body or {}
        return rw(lambda con: sweeps.save_variant(con, str(b.get("alias", "")), str(b.get("canonical", "")), str(b.get("note", ""))) or {"ok": True})

    def variant_del(ctx, m, body, q=None):
        return rw(lambda con: {"deleted": con.execute("DELETE FROM name_variants WHERE alias=?", (str((q or {}).get("alias", "")),)).rowcount})

    def rule_put(ctx, m, body, q=None):
        b = body or {}
        def go(con):
            sweeps.seed_rules(con)
            return {"id": sweeps.save_rule(con, str(b.get("title_pattern", "")), str(b.get("credential_pattern", "")), str(b.get("note", "")), b.get("id"))}
        return rw(go)

    def rule_del(ctx, m, body, q=None):
        def go(con):
            sweeps.seed_rules(con)
            return {"deleted": con.execute("DELETE FROM role_rules WHERE id=?", (int(m.group(1)),)).rowcount}
        return rw(go)

    routes.add("GET", r"/api/sweeps", listing)
    routes.add("POST", r"/api/sweeps", create)
    routes.add("GET", r"/api/sweeps/lists", lists)
    routes.add("PUT", r"/api/sweeps/variants", variant_put)
    routes.add("DELETE", r"/api/sweeps/variants", variant_del)
    routes.add("PUT", r"/api/sweeps/rules", rule_put)
    routes.add("DELETE", r"/api/sweeps/rules/(\d+)", rule_del)
    routes.add("GET", r"/api/sweeps/member/([0-9a-f-]{36})", member)
    routes.add("PUT", r"/api/sweeps/member/([0-9a-f-]{36})/match", set_match)
    routes.add("PUT", r"/api/sweeps/member/([0-9a-f-]{36})/review", set_review)
    routes.add("GET", r"/api/sweeps/([a-z0-9-]+)", detail)
    routes.add("PUT", r"/api/sweeps/([a-z0-9-]+)", update)
    routes.add("POST", r"/api/sweeps/([a-z0-9-]+)/roster", roster)
    routes.add("GET", r"/api/sweeps/([a-z0-9-]+)/export\.csv", export)
    routes.add("PUT", r"/api/sweeps/([a-z0-9-]+)/watch", watch)
