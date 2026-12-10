"""API for the Connections page: a graph around chosen entities.

Edges come from four places, each labelled so the reader knows how strong it is:
  relation  a fact that points at another entity (employer, address on a filing, ...)
  link      a relationship someone recorded by hand, with a kind, confidence and note
  action    a request or outreach between an entity and the agency or person it was sent to
  evidence  two entities named in the same evidence item (weak: they only appear together). Items naming more than
            MAX_SHARED entities (rosters, agendas) are ignored.
"""
import re
from datastore import store
from . import _db

KINDS = ("relation", "link", "action", "evidence")
CONFIDENCE = ("unrated", "low", "medium", "high")
MAX_SEEDS, MAX_NODES, MAX_SHARED = 12, 80, 25
EV = re.compile(r"EV-\d{4}")

def _ids(s, limit):
    return list(dict.fromkeys(i for i in (s or "").split(",") if re.fullmatch(r"[0-9a-f-]{36}", i)))[:limit]

def register(routes, ctx):
    def graph(ctx, m, body, q=None):
        q = q or {}
        seeds = _ids(q.get("seeds"), MAX_SEEDS)
        via = [k for k in (q.get("via") or ",".join(KINDS)).split(",") if k in KINDS]
        con = _db.ro(ctx)
        empty = {"nodes": [], "edges": [], "truncated": False}
        if con is None:
            return 200, empty
        try:
            if not seeds:
                return 200, empty
            ph = lambda xs: ",".join("?" * len(xs))
            edges = {}                                       # (a, b, kind, label) -> edge, a < b so each pair appears once per kind and label

            def add(a, b, kind, label, **extra):
                if a == b or not a or not b:
                    return
                a, b = sorted((a, b))
                e = edges.setdefault((a, b, kind, label), {"a": a, "b": b, "kind": kind, "label": label, "count": 0})
                e["count"] += 1
                e.update({k: v for k, v in extra.items() if v})

            if "relation" in via:
                for r in con.execute(f"SELECT entity_id, related_entity_id, field, value, source_evidence FROM facts WHERE related_entity_id IS NOT NULL AND (entity_id IN ({ph(seeds)}) OR related_entity_id IN ({ph(seeds)}))", seeds + seeds):
                    add(r[0], r[1], "relation", r[2], note=r[3], evidence=r[4])
            if "link" in via:
                for r in con.execute(f"SELECT a_entity_id, b_entity_id, kind, confidence, note, source_evidence, id FROM links WHERE a_entity_id IN ({ph(seeds)}) OR b_entity_id IN ({ph(seeds)})", seeds + seeds):
                    add(r[0], r[1], "link", r[2], confidence=r[3], note=r[4], evidence=r[5], link_id=r[6])
            if "action" in via:
                for r in con.execute(f"SELECT subject_entity_id, to_entity_id, title, source_evidence FROM actions WHERE subject_entity_id IS NOT NULL AND to_entity_id IS NOT NULL AND (subject_entity_id IN ({ph(seeds)}) OR to_entity_id IN ({ph(seeds)}))", seeds + seeds):
                    add(r[0], r[1], "action", "request", note=r[2], evidence=r[3])
            if "evidence" in via:
                evs = set()
                for (s,) in con.execute(f"SELECT source_evidence FROM facts WHERE entity_id IN ({ph(seeds)}) UNION SELECT source_evidence FROM entities WHERE id IN ({ph(seeds)})", seeds + seeds):
                    evs.update(EV.findall(s or ""))
                members = {}
                for ev in sorted(evs)[:60]:
                    pat = f"%{ev}%"
                    ids = {r[0] for r in con.execute("SELECT entity_id FROM facts WHERE source_evidence LIKE ? UNION SELECT id FROM entities WHERE source_evidence LIKE ? LIMIT ?", (pat, pat, MAX_SHARED + 2))}
                    if len(ids) <= MAX_SHARED:
                        members[ev] = ids
                for ev, ids in members.items():
                    for s in seeds:
                        if s in ids:
                            for o in ids - {s}:
                                add(s, o, "evidence", ev)
            node_ids = list(dict.fromkeys(seeds + [x for e in edges.values() for x in (e["a"], e["b"])]))
            truncated = len(node_ids) > MAX_NODES
            if truncated:                                    # keep seeds and the most strongly connected neighbours
                weight = {}
                for e in edges.values():
                    for x in (e["a"], e["b"]):
                        weight[x] = weight.get(x, 0) + (1 if e["kind"] == "evidence" else 5)
                node_ids = seeds + sorted((n for n in node_ids if n not in seeds), key=lambda n: -weight.get(n, 0))[:MAX_NODES - len(seeds)]
            keep = set(node_ids)
            nodes = [{"id": r[0], "name": r[1], "type": r[2], "seed": r[0] in seeds} for r in con.execute(f"SELECT id, name, type FROM entities WHERE id IN ({ph(node_ids)})", node_ids)]
            out = [e for e in edges.values() if e["a"] in keep and e["b"] in keep]
            return 200, {"nodes": nodes, "edges": out, "truncated": truncated}
        finally:
            con.close()

    def add_link(ctx, m, body, q=None):
        b = body or {}
        a, c = str(b.get("a", "")), str(b.get("b", ""))
        kind = re.sub(r"\s+", " ", str(b.get("kind") or "associated")).strip()[:60] or "associated"
        conf, ev = b.get("confidence", "unrated"), str(b.get("source_evidence", "")).strip()
        if not (re.fullmatch(r"[0-9a-f-]{36}", a) and re.fullmatch(r"[0-9a-f-]{36}", c)) or a == c:
            return 400, {"error": "two different entities are required"}
        if conf not in CONFIDENCE:
            return 400, {"error": "unknown confidence"}
        if ev and not re.fullmatch(r"EV-\d{4}(;\s*EV-\d{4})*", ev):
            return 400, {"error": "evidence must be EV ids like EV-0001; EV-0002"}
        con = store.connect(_db.path(ctx))
        try:
            if con.execute(f"SELECT COUNT(*) FROM entities WHERE id IN (?,?)", (a, c)).fetchone()[0] != 2:
                return 404, {"error": "no such entity"}
            lid = store.new_id()
            con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,confidence,note,source_evidence,created) VALUES (?,?,?,?,?,?,?,?)",
                        (lid, a, c, kind, conf, str(b.get("note", ""))[:1000], ev, store.today()))
            con.commit()
            return 200, {"id": lid}
        finally:
            con.close()

    def del_link(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            n = con.execute("DELETE FROM links WHERE id=?", (m.group(1),)).rowcount
            con.commit()
            return (200, {"deleted": n}) if n else (404, {"error": "no such link"})
        finally:
            con.close()

    routes.add("GET", r"/api/graph", graph)
    routes.add("POST", r"/api/links", add_link)
    routes.add("DELETE", r"/api/links/([0-9a-f-]{36})", del_link)
