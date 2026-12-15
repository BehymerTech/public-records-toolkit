"""API for the Connections page: a weighted connection tracker.

A connection (edge) has a status that is also its weight, as in a hand-built evidence map:
  confirmed      3  a public record or primary document backs it (all connections read from records are confirmed)
  self_reported  2  the subject's own résumé, posts or statements
  unverified     1  a single secondary source, or only being named in the same evidence item
Edges come from recorded links (made by hand, with a label, basis and source pages), relationships stored in records, requests or outreach between
two entities, and, weakest, two entities named in the same evidence item (items naming more than MAX_SHARED entities are ignored).
A node's weight is how strongly it ties to the focus (the entities you started from): the summed weights of its edges to the focus, plus a quarter of the
weight carried through its other neighbours. With no focus, the weight is the summed weight of its own edges.
Entities belong to groups (clusters) kept in entity_groups; the first is the main one.
"""
import re
from datastore import store
from . import _db

KINDS = ("relation", "link", "action", "evidence")
STATUS = {"confirmed": 3, "self_reported": 2, "unverified": 1, "rumored": 0.5}
MAX_SEEDS, MAX_NODES, MAX_SHARED = 12, 400, 25
EV = re.compile(r"EV-\d{4}")
UUID = re.compile(r"[0-9a-f-]{36}")

def _ids(s, limit):
    return list(dict.fromkeys(i for i in (s or "").split(",") if UUID.fullmatch(i)))[:limit]

def clean_urls(v):
    """(urls, error). One http(s) address per line."""
    lines = [x.strip() for x in str(v or "").replace(",", "\n").splitlines() if x.strip()]
    if len(lines) > 10 or any(len(x) > 500 or not re.match(r"https?://[^\s]+$", x, re.I) for x in lines):
        return None, "source pages must be http or https addresses, one per line (up to 10)"
    return "\n".join(lines), None

def register(routes, ctx):
    def graph(ctx, m, body, q=None):
        q = q or {}
        seeds = _ids(q.get("seeds"), MAX_SEEDS)
        focus_ids = _ids(q.get("focus"), MAX_SEEDS)
        via = [k for k in (q.get("via") or ",".join(KINDS)).split(",") if k in KINDS]
        con = _db.ro(ctx)
        empty = {"nodes": [], "edges": [], "truncated": False, "groups": []}
        if con is None:
            return 200, empty
        try:
            ph = lambda xs: ",".join("?" * len(xs))
            edges = []

            def add(a, b, kind, label, status, **extra):
                if a and b and a != b:
                    edges.append({"a": a, "b": b, "kind": kind, "label": label, "status": status, **extra})

            def link_rows(where, args):
                for r in con.execute(f"SELECT a_entity_id, b_entity_id, kind, status, basis, urls, source_evidence, id FROM links {where}", args):
                    add(r[0], r[1], "link", r[2], r[3], basis=r[4], urls=[u for u in r[5].splitlines() if u], evidence=r[6], link_id=r[7])

            if "link" in via:
                link_rows(f"WHERE a_entity_id IN ({ph(seeds)}) OR b_entity_id IN ({ph(seeds)})" if seeds else "", seeds + seeds if seeds else [])
            if seeds:
                if "relation" in via:
                    for r in con.execute(f"SELECT entity_id, related_entity_id, field, value, source_evidence FROM facts WHERE related_entity_id IS NOT NULL AND (entity_id IN ({ph(seeds)}) OR related_entity_id IN ({ph(seeds)}))", seeds + seeds):
                        add(r[0], r[1], "relation", r[2], "confirmed", basis=r[3], evidence=r[4])
                if "action" in via:
                    for r in con.execute(f"SELECT subject_entity_id, to_entity_id, title, source_evidence FROM actions WHERE subject_entity_id IS NOT NULL AND to_entity_id IS NOT NULL AND (subject_entity_id IN ({ph(seeds)}) OR to_entity_id IN ({ph(seeds)}))", seeds + seeds):
                        add(r[0], r[1], "action", "request", "confirmed", basis=r[2], evidence=r[3])
                if "evidence" in via:
                    evs = set()
                    for (s,) in con.execute(f"SELECT source_evidence FROM facts WHERE entity_id IN ({ph(seeds)}) UNION SELECT source_evidence FROM entities WHERE id IN ({ph(seeds)})", seeds + seeds):
                        evs.update(EV.findall(s or ""))
                    for ev in sorted(evs)[:60]:
                        pat = f"%{ev}%"
                        ids = {r[0] for r in con.execute("SELECT entity_id FROM facts WHERE source_evidence LIKE ? UNION SELECT id FROM entities WHERE source_evidence LIKE ? LIMIT ?", (pat, pat, MAX_SHARED + 2))}
                        if len(ids) <= MAX_SHARED:
                            for s in seeds:
                                if s in ids:
                                    for o in ids - {s}:
                                        add(s, o, "evidence", ev, "unverified", basis="Named in the same evidence item; that alone is not a relationship.", evidence=ev)
            node_ids = list(dict.fromkeys(seeds + [x for e in edges for x in (e["a"], e["b"])]))
            truncated = len(node_ids) > MAX_NODES
            if truncated:
                w = {}
                for e in edges:
                    for x in (e["a"], e["b"]):
                        w[x] = w.get(x, 0) + STATUS[e["status"]]
                node_ids = seeds + sorted((n for n in node_ids if n not in seeds), key=lambda n: -w.get(n, 0))[:MAX_NODES - len(seeds)]
            if not node_ids:
                return 200, empty
            keep = set(node_ids)
            if seeds and "link" in via:                      # recorded links between the neighbours too, not only to the seeds
                have = {e["link_id"] for e in edges if e["kind"] == "link"}
                link_rows(f"WHERE a_entity_id IN ({ph(node_ids)}) AND b_entity_id IN ({ph(node_ids)})", node_ids + node_ids)
                seen, out = set(), []
                for e in edges:
                    if e["kind"] == "link":
                        if e["link_id"] in seen:
                            continue
                        seen.add(e["link_id"])
                    out.append(e)
                edges = out
            edges = [e for e in edges if e["a"] in keep and e["b"] in keep]
            # weights
            if not focus_ids and not seeds:                  # the tracker's default focus: whoever is in the "Subject" group
                focus_ids = [r[0] for r in con.execute("SELECT entity_id FROM entity_groups WHERE grp='Subject' LIMIT ?", (MAX_SEEDS,))]
            direct, focus = {}, set(focus_ids or seeds) & keep
            for e in edges:
                sw = STATUS[e["status"]]
                if focus:
                    if e["a"] in focus and e["b"] not in focus: direct[e["b"]] = direct.get(e["b"], 0) + sw
                    if e["b"] in focus and e["a"] not in focus: direct[e["a"]] = direct.get(e["a"], 0) + sw
                else:
                    direct[e["a"]] = direct.get(e["a"], 0) + sw
                    direct[e["b"]] = direct.get(e["b"], 0) + sw
            weight = dict(direct)
            if focus:
                for e in edges:
                    for p, o in ((e["a"], e["b"]), (e["b"], e["a"])):
                        if p not in focus and o not in focus and direct.get(o):
                            weight[p] = weight.get(p, 0) + min(STATUS[e["status"]], direct[o]) * 0.25
            rows = con.execute(f"SELECT id, name, type, description FROM entities WHERE id IN ({ph(node_ids)})", node_ids).fetchall()
            kinds = dict(con.execute(f"SELECT entity_id, value FROM facts WHERE field='map_type' AND entity_id IN ({ph(node_ids)})", node_ids).fetchall())
            groups = {}
            for eid, g in con.execute(f"SELECT entity_id, grp FROM entity_groups WHERE entity_id IN ({ph(node_ids)}) ORDER BY rank, grp", node_ids):
                groups.setdefault(eid, []).append(g)
            nodes = [{"id": r[0], "name": r[1], "type": r[2], "map_type": kinds.get(r[0], ""), "sub": (r[3] or "")[:200], "groups": groups.get(r[0], []),
                      "weight": round(weight.get(r[0], 0), 2), "focus": r[0] in focus} for r in rows]
            for e in edges:
                e["weight"] = STATUS[e["status"]]
            allgroups = [g for (g,) in con.execute("SELECT grp FROM entity_groups GROUP BY grp ORDER BY COUNT(*) DESC")]
            return 200, {"nodes": nodes, "edges": edges, "truncated": truncated, "groups": allgroups, "tracker": not seeds}
        finally:
            con.close()

    def fields(b, partial=False):
        """Validate link fields from a request body. Returns (values, error)."""
        out = {}
        if "kind" in b or not partial:
            out["kind"] = re.sub(r"\s+", " ", str(b.get("kind") or "associated")).strip()[:200] or "associated"
        if "status" in b or not partial:
            out["status"] = b.get("status", "unverified")
            if out["status"] not in STATUS:
                return None, "status must be confirmed, self_reported, unverified or rumored"
        if "basis" in b or not partial:
            out["basis"] = str(b.get("basis", ""))[:4000]
        if "urls" in b or not partial:
            out["urls"], err = clean_urls(b.get("urls", ""))
            if err:
                return None, err
        if "source_evidence" in b or not partial:
            ev = str(b.get("source_evidence", "")).strip()
            if ev and not re.fullmatch(r"EV-\d{4}(;\s*EV-\d{4})*", ev):
                return None, "evidence must be EV ids like EV-0001; EV-0002"
            out["source_evidence"] = ev
        return out, None

    def add_link(ctx, m, body, q=None):
        b = body or {}
        a, c = str(b.get("a", "")), str(b.get("b", ""))
        if not (UUID.fullmatch(a) and UUID.fullmatch(c)) or a == c:
            return 400, {"error": "two different entities are required"}
        v, err = fields(b)
        if err:
            return 400, {"error": err}
        con = store.connect(_db.path(ctx))
        try:
            if con.execute("SELECT COUNT(*) FROM entities WHERE id IN (?,?)", (a, c)).fetchone()[0] != 2:
                return 404, {"error": "no such entity"}
            lid = store.new_id()
            con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,urls,source_evidence,created) VALUES (?,?,?,?,?,?,?,?,?)",
                        (lid, a, c, v["kind"], v["status"], v["basis"], v["urls"], v["source_evidence"], store.today()))
            con.commit()
            return 200, {"id": lid}
        finally:
            con.close()

    def edit_link(ctx, m, body, q=None):
        v, err = fields(body or {}, partial=True)
        if err:
            return 400, {"error": err}
        if not v:
            return 400, {"error": "nothing to change"}
        con = store.connect(_db.path(ctx))
        try:
            n = con.execute(f"UPDATE links SET {','.join(k + '=?' for k in v)} WHERE id=?", [*v.values(), m.group(1)]).rowcount
            con.commit()
            return (200, {"id": m.group(1)}) if n else (404, {"error": "no such link"})
        finally:
            con.close()

    def del_link(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            n = con.execute("DELETE FROM links WHERE id=?", (m.group(1),)).rowcount
            con.execute("DELETE FROM comments WHERE target_type='link' AND target_id=?", (m.group(1),))
            con.commit()
            return (200, {"deleted": n}) if n else (404, {"error": "no such link"})
        finally:
            con.close()

    def set_groups(ctx, m, body, q=None):
        gs = (body or {}).get("groups")
        if not isinstance(gs, list) or len(gs) > 5 or not all(isinstance(g, str) and 0 < len(g.strip()) <= 60 for g in gs):
            return 400, {"error": "groups must be a list of up to 5 names, each up to 60 characters"}
        gs = list(dict.fromkeys(g.strip() for g in gs))
        con = store.connect(_db.path(ctx))
        try:
            if con.execute("SELECT 1 FROM entities WHERE id=?", (m.group(1),)).fetchone() is None:
                return 404, {"error": "no such entity"}
            con.execute("DELETE FROM entity_groups WHERE entity_id=?", (m.group(1),))
            con.executemany("INSERT INTO entity_groups(entity_id,grp,rank) VALUES (?,?,?)", [(m.group(1), g, i) for i, g in enumerate(gs)])
            con.commit()
            return 200, {"groups": gs}
        finally:
            con.close()

    routes.add("GET", r"/api/graph", graph)
    routes.add("POST", r"/api/links", add_link)
    routes.add("PUT", r"/api/links/([0-9a-f-]{36})", edit_link)
    routes.add("DELETE", r"/api/links/([0-9a-f-]{36})", del_link)
    routes.add("PUT", r"/api/entities/([0-9a-f-]{36})/groups", set_groups)
