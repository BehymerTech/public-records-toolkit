"""API for the People page: search entities (people, businesses, addresses) and open one with its facts, grouped by field."""
from datastore import careers, duplicates as dups, households, merge, narrative, photos, query, store, tags
import re
from . import _db
from .. import who

EV_RE = re.compile(r"EV-\d{4}")

TYPES = ("Person", "Business", "Address", "Social")
SORTS = {"birth": "(SELECT value FROM facts f WHERE f.entity_id=e.id AND f.field IN ('birth_date','birth_year') ORDER BY f.field LIMIT 1)",
         "name": "e.name COLLATE NOCASE", "type": "e.type",
         "state_id": "(SELECT value FROM facts f WHERE f.entity_id=e.id AND f.field='state_id' LIMIT 1)",
         "facts": "(SELECT COUNT(*) FROM facts f WHERE f.entity_id=e.id)", "sources": "e.source_evidence", "updated": "e.updated"}

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0}
        try:
            where, args = [], []
            if q.get("type") in TYPES:
                where.append("e.type=?"); args.append(q["type"])
            flag = q.get("flag")
            if flag == "ambiguous":
                where.append("EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='bucket')")
            elif flag == "state_id":
                where.append("EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='state_id')")
            elif flag == "dupes":
                where.append("e.type='Person' AND e.name_key!='' AND (SELECT COUNT(*) FROM entities x WHERE x.type='Person' AND x.name_key=e.name_key)>1")
            elif flag == "no_id":
                where.append("e.type='Person' AND NOT EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='state_id')")
            if q.get("q"):
                try:
                    qsql, qargs = query.compile(q["q"])
                except query.QueryError as e:
                    return 400, {"error": f"query: {e.msg}", "pos": e.pos}
                if qsql:
                    where.append(qsql); args += qargs
            sel = [t for t in (q.get("tags") or "").split(",") if t][:12]       # tag filter chips: all of them (tag_mode=any: at least one)
            if sel:
                marks = ",".join("?" * len(sel))
                if q.get("tag_mode") == "any":
                    where.append(f"EXISTS (SELECT 1 FROM entity_tags t WHERE t.entity_id=e.id AND t.source!='suppressed' AND t.tag_id IN ({marks}))")
                else:
                    where.append(f"(SELECT COUNT(DISTINCT t.tag_id) FROM entity_tags t WHERE t.entity_id=e.id AND t.source!='suppressed' AND t.tag_id IN ({marks}))={len(set(sel))}")
                args += sel if q.get("tag_mode") == "any" else sorted(set(sel))
            w = "WHERE " + " AND ".join(where) if where else ""
            total = con.execute(f"SELECT COUNT(*) FROM entities e {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            dflt = "e.name_key, e.id" if flag == "dupes" else "e.name COLLATE NOCASE, e.id"
            order = _db.order_by(q, SORTS, dflt, dflt)
            oargs = []
            if q.get("sort") == "match" and (q.get("q") or "").strip():        # best match first (the header search): the whole name, then a whole word, then the start of a word
                t = (q.get("q") or "").strip().lower()
                e_ = _db.like(t)[1:-1]                                        # escaped, without the % around it
                esc = " ESCAPE '\\'"
                order = ("ORDER BY CASE WHEN lower(e.name)=? THEN 0 WHEN lower(e.name) LIKE ?" + esc + " THEN 1 WHEN (lower(e.name) LIKE ?" + esc + " OR lower(e.name) LIKE ?" + esc + ") THEN 2 "
                         "WHEN lower(e.name) LIKE ?" + esc + " THEN 3 WHEN lower(e.name) LIKE ?" + esc + " THEN 4 ELSE 5 END, e.name COLLATE NOCASE, e.id")
                oargs = [t, e_ + " %", "% " + e_ + " %", "% " + e_, e_ + "%", "% " + e_ + "%"]
            rows = [dict(r) for r in con.execute(
                f"""SELECT e.id, e.type, e.name, e.raw_name, e.name_key, e.description, e.source_evidence, e.updated,
                           (SELECT COUNT(*) FROM facts f WHERE f.entity_id=e.id) AS fact_count,
                           (SELECT value FROM facts f WHERE f.entity_id=e.id AND f.field='state_id' LIMIT 1) AS state_id,
                           (SELECT value FROM facts f WHERE f.entity_id=e.id AND f.field IN ('birth_date','birth_year') ORDER BY f.field LIMIT 1) AS birth,
                           CASE WHEN e.type='Person' AND e.name_key!='' THEN (SELECT COUNT(*) FROM entities x WHERE x.type='Person' AND x.name_key=e.name_key) ELSE 1 END AS same_name,
                           EXISTS (SELECT 1 FROM facts f WHERE f.entity_id=e.id AND f.field='bucket') AS ambiguous
                    FROM entities e {w} {order} LIMIT ? OFFSET ?""", args + oargs + [limit, offset])]
            tg = tags.of_entities(con, [r["id"] for r in rows])
            main = {a: b for a, b in con.execute(f"SELECT entity_id, id FROM entity_photos WHERE is_primary=1 AND entity_id IN ({','.join('?' * len(rows))})", [r["id"] for r in rows])} if rows else {}
            for r in rows:
                r["tags"] = tg[r["id"]]
                r["photo"] = main.get(r["id"])
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset}
        finally:
            con.close()

    def detail(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            e = con.execute("SELECT * FROM entities WHERE id=?", (m.group(1),)).fetchone()
            if e is None:
                return 404, {"error": "no such entity"}
            per_field = _db.intval(q.get("limit"), 100, 1, 5000)
            groups = {}
            for f, n in con.execute("SELECT field, COUNT(*) FROM facts WHERE entity_id=? GROUP BY field ORDER BY field", (e["id"],)):
                rows = [dict(r) for r in con.execute(
                    """SELECT f.id, f.value, f.note, f.date, f.date_end, f.source_evidence, f.tier, f.record_ref, f.match_basis, f.loaded_from, r.name AS related_name, f.related_entity_id
                       FROM facts f LEFT JOIN entities r ON r.id=f.related_entity_id WHERE f.entity_id=? AND f.field=?
                       ORDER BY (f.date IS NULL), f.date DESC, f.value LIMIT ?""", (e["id"], f, per_field))]
                groups[f] = {"count": n, "shown": len(rows), "rows": rows}
            incoming = [dict(r) for r in con.execute(
                """SELECT f.field, f.value, e2.id, e2.name, e2.type FROM facts f JOIN entities e2 ON e2.id=f.entity_id
                   WHERE f.related_entity_id=? LIMIT 50""", (e["id"],))]
            actions = [dict(r) for r in con.execute(
                "SELECT id, ref, kind, title, status, status_basis FROM actions WHERE subject_entity_id=? OR to_entity_id=? ORDER BY ref LIMIT 50", (e["id"], e["id"]))]
            notes = [dict(r) for r in con.execute(
                "SELECT id, kind, meeting_date, title FROM board_notes WHERE entity_id=? ORDER BY meeting_date DESC LIMIT 50", (e["id"],))]
            aliases = [dict(r) for r in con.execute("SELECT id, alias, source, note, created FROM entity_aliases WHERE entity_id=? ORDER BY alias", (e["id"],))]
            # social accounts: a Social entity lists its owners; a person or business lists its accounts (links of kind "account of")
            owners = [dict(r) for r in con.execute(
                """SELECT l.id AS link_id, o.id, o.name, o.type, l.status, l.basis FROM links l JOIN entities o ON o.id=l.b_entity_id
                   WHERE l.a_entity_id=? AND l.kind='account of' ORDER BY o.name""", (e["id"],))]
            accounts = [dict(r) for r in con.execute(
                """SELECT l.id AS link_id, s.id, s.name, l.status, l.basis,
                          (SELECT value FROM facts WHERE entity_id=s.id AND field='profile_url' LIMIT 1) AS url
                   FROM links l JOIN entities s ON s.id=l.a_entity_id WHERE l.b_entity_id=? AND l.kind='account of' ORDER BY s.name""", (e["id"],))]
            connections = [dict(r) for r in con.execute(
                """SELECT l.id, l.kind, l.status, l.basis, o.id AS other_id, o.name AS other_name, o.type AS other_type,
                          CASE WHEN l.a_entity_id=? THEN 'out' ELSE 'in' END AS direction
                   FROM links l JOIN entities o ON o.id=CASE WHEN l.a_entity_id=? THEN l.b_entity_id ELSE l.a_entity_id END
                   WHERE (l.a_entity_id=? OR l.b_entity_id=?) AND l.kind!='account of' ORDER BY o.name LIMIT 200""", (e["id"],) * 4)]
            findings = [dict(r) for r in con.execute("SELECT id, category, status, role, issue, detail, notified, source_evidence, tier FROM findings WHERE entity_id=? ORDER BY category, issue LIMIT 100", (e["id"],))]
            claims = [dict(r) for r in con.execute("SELECT id, ref, claim, status, confidence, source_evidence FROM claims WHERE subject_entity_id=? ORDER BY ref LIMIT 100", (e["id"],))]
            cited = sorted({x for src in [e["source_evidence"]] + [r[0] for r in con.execute("SELECT DISTINCT source_evidence FROM facts WHERE entity_id=?", (e["id"],))]
                            for x in EV_RE.findall(src or "")})[:300]
            evidence = [dict(r) for r in con.execute(f"SELECT ev_id, title, type, tier, collected FROM evidence WHERE ev_id IN ({','.join('?' * len(cited))}) ORDER BY ev_id", cited)] if cited else []
            board = []
            if e["type"] == "Person":                        # what this person did on a board: roll calls they are on, motions moved or seconded
                for bid, bname in con.execute("SELECT DISTINCT n.board_id, b.name FROM board_notes n JOIN entities b ON b.id=n.board_id WHERE n.kind='vote' AND (n.mover=? OR n.seconder=? OR n.ballots_json LIKE ? ESCAPE '\\')",
                                              (e["name"], e["name"], '%"' + _db.like(e["name"])[1:-1] + '":%')).fetchall():
                    r = con.execute("""SELECT SUM(ballots_json LIKE ? ESCAPE '\\'), SUM(mover=?), SUM(seconder=?), MIN(meeting_date), MAX(meeting_date) FROM board_notes WHERE board_id=? AND kind='vote'""",
                                    ('%"' + _db.like(e["name"])[1:-1] + '":%', e["name"], e["name"], bid)).fetchone()
                    board.append({"board_id": bid, "board": bname, "roll_calls": r[0] or 0, "moved": r[1] or 0, "seconded": r[2] or 0, "first": r[3], "last": r[4]})
            return 200, {"entity": dict(e), "aliases": aliases, "facts": groups, "connections": connections, "findings": findings, "claims": claims, "evidence_cited": evidence, "board_activity": board, "incoming": incoming, "actions": actions, "board_notes": notes,
                         "owners": owners, "accounts": accounts, "tags": tags.of_entities(con, [e["id"]])[e["id"]],
                         "photos": photos.of_entities(con, [e["id"]])[e["id"]], "narrative_task": narrative.task(con, e["id"]),
                         "same_address": households.same_address(con, e["id"]) if e["type"] in ("Person", "Business") else []}
        finally:
            con.close()

    def ids_of(body):
        ids = (body or {}).get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) and len(i) == 36 for i in ids) or len(ids) > 50:
            raise merge.MergeError("send ids: a list of 2 to 50 ids")
        return ids

    def merge_check(ctx, m, body, q=None):
        if not _db.path(ctx).exists():
            return 404, {"error": "no datastore"}
        con = _db.ro(ctx)
        try:
            return 200, merge.check(con, ids_of(body))
        except merge.MergeError as e:
            return 400, {"error": str(e)}
        finally:
            con.close()

    def merge_do(ctx, m, body, q=None):
        if not _db.path(ctx).exists():
            return 404, {"error": "no datastore"}
        con = store.connect(_db.path(ctx))
        try:
            ids = ids_of(body)
            keep = (body or {}).get("keep")
            if keep not in ids:
                return 400, {"error": "keep must be one of the selected people"}
            res = merge.merge(con, keep, [i for i in ids if i != keep], how="ui")
            return 200, {**res, "kept": keep}
        except merge.MergeError as e:
            return 409, {"error": str(e)}
        finally:
            con.close()

    def merges_list(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            return 200, [dict(r) for r in con.execute(
                """SELECT m.id, m.merged_at, m.kept_id, m.lost_name, m.how, m.undone_at, k.name AS kept_name
                   FROM merges m LEFT JOIN entities k ON k.id=m.kept_id ORDER BY m.merged_at DESC, m.rowid DESC LIMIT 100""")]
        finally:
            con.close()

    def merge_undo(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            return 200, merge.undo(con, m.group(1))
        except merge.MergeError as e:
            return 409, {"error": str(e)}
        finally:
            con.close()

    def duplicates(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"groups": 0, "people": 0}
        try:
            g = con.execute("SELECT COUNT(*), COALESCE(SUM(n),0) FROM (SELECT COUNT(*) n FROM entities WHERE type='Person' AND name_key!='' GROUP BY name_key HAVING n>1)").fetchone()
            return 200, {"groups": g[0], "people": g[1]}
        finally:
            con.close()

    def _career_pairs(con, pairs):
        cache = {}
        ev = lambda e: cache.setdefault(e, careers.events(con, e))
        return {(p[0], p[1]): careers.align(ev(p[0]), ev(p[1])) for p in pairs}

    def _group_career(rs):
        vs = [r["verdict"] for r in rs]
        if "separate" in vs: return "separate"
        if vs and all(v == "lines up" for v in vs): return "lines up"
        if any(v in ("lines up", "consistent") for v in vs): return "consistent"
        return "no overlap"

    def _groups(con):
        cleared = {r[0] for r in con.execute("SELECT entity_id FROM entity_tags WHERE tag_id=? AND source='suppressed'", (dups.TAG,))}
        pairs = [p for p in dups.candidates(con) if not (p[0] in cleared and p[1] in cleared)]
        return pairs, dups._components(pairs)

    def join_aligned(ctx, m, body, q=None):
        """Join every group whose pay histories line up for each pair in it and that the merge check allows. {"dry_run": true} only counts them."""
        con = store.connect(_db.path(ctx))
        try:
            pairs, comps = _groups(con)
            cp = _career_pairs(con, pairs)
            todo = []
            for comp in comps:
                ids = set(comp)
                rs = [cp[(p[0], p[1])] for p in pairs if p[0] in ids]
                if len(comp) > 8 or _group_career(rs) != "lines up" or merge.check(con, comp)["conflicts"]:
                    continue
                weight = lambda e: (bool(con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='state_id'", (e,)).fetchone()), con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (e,)).fetchone()[0])
                keep = max(comp, key=weight)
                todo.append((keep, [e for e in comp if e != keep]))
            if (body or {}).get("dry_run"):
                return 200, {"groups": len(todo)}
            done = 0
            for keep, lose in todo:
                try:
                    merge.merge(con, keep, lose, how="pay-history"); done += 1
                except merge.MergeError:
                    continue
            con.commit()
            return 200, {"groups": done}
        finally:
            con.close()

    def duplicate_groups(ctx, m, body, q=None):
        """Possible duplicates grouped by partner: records joined by a candidate pair form one group. Each group lists its members (with what identifies them),
        the pairs and why, and any conflict that would stop a join."""
        con = _db.ro(ctx)
        if con is None:
            return 200, {"groups": []}
        try:
            cleared = {r[0] for r in con.execute("SELECT entity_id FROM entity_tags WHERE tag_id=? AND source='suppressed'", (dups.TAG,))}
            pairs = [p for p in dups.candidates(con) if not (p[0] in cleared and p[1] in cleared)]          # both marked "not a duplicate": settled
            cp = _career_pairs(con, pairs)
            rank = {"high": 0, "possible": 1}
            out = []
            for comp in dups._components(pairs):
                ids = set(comp)
                ps = [p for p in pairs if p[0] in ids]
                members = []
                for e in comp:
                    r = con.execute("SELECT id, type, name, raw_name FROM entities WHERE id=?", (e,)).fetchone()
                    if r is None:
                        continue
                    fv = lambda f: [x[0] for x in con.execute("SELECT DISTINCT value FROM facts WHERE entity_id=? AND field=? LIMIT 3", (e, f))]
                    tag = con.execute("SELECT source FROM entity_tags WHERE entity_id=? AND tag_id=?", (e, dups.TAG)).fetchone()
                    members.append({"id": r[0], "type": r[1], "name": r[2], "raw_name": r[3], "facts": con.execute("SELECT COUNT(*) FROM facts WHERE entity_id=?", (e,)).fetchone()[0],
                                    "state_ids": fv("state_id"), "birth_years": fv("birth_year"), "tag": tag[0] if tag else ""})
                names = {x["id"]: x["name"] for x in members}
                members.sort(key=lambda x: (-bool(x["state_ids"]), -x["facts"], x["name"]))
                pay = careers.timeline(con, [x["id"] for x in members])
                chk = merge.check(con, [x["id"] for x in members]) if 2 <= len(members) <= 50 else {"conflicts": ["too many records to join at once"], "warnings": []}
                out.append({"id": members[0]["id"], "type": members[0]["type"], "members": members, "confidence": min((p[3] for p in ps), key=lambda c: rank.get(c, 2)),
                            "pairs": [{"a": names.get(p[0], ""), "b": names.get(p[1], ""), "reason": p[2], "confidence": p[3], "career": cp[(p[0], p[1])]["verdict"], "career_why": "; ".join(cp[(p[0], p[1])]["reasons"])} for p in ps],
                            "pay": pay[0], "pay_more": pay[1], "career": _group_career([cp[(p[0], p[1])] for p in ps]),
                            "conflicts": chk["conflicts"], "warnings": chk["warnings"]})
            out.sort(key=lambda g: (rank.get(g["confidence"], 2), g["type"], g["members"][0]["name"]))
            return 200, {"groups": out}
        finally:
            con.close()

    def duplicates_dismiss(ctx, m, body, q=None):
        """Say these records are not duplicates: the tag is removed from each and the rule never puts it back."""
        con = store.connect(_db.path(ctx))
        try:
            ids = ids_of(body)
            n = 0
            for i, a in enumerate(ids):              # every chosen pair is recorded as different, so a join of them is refused later too
                for b in ids[i + 1:]:
                    dups.separate(con, a, b, "marked not duplicates on Manage possible duplicates", "investigator")
            for e in ids:
                if con.execute("SELECT 1 FROM entity_tags WHERE entity_id=? AND tag_id=?", (e, dups.TAG)).fetchone():
                    tags.remove(con, e, dups.TAG); n += 1
            con.commit()
            return 200, {"cleared": n}
        except merge.MergeError as e:
            return 400, {"error": str(e)}
        finally:
            con.close()

    if _db.path(ctx).exists():                        # bring an older database up to the current schema once, at start
        store.connect(_db.path(ctx)).close()
    def narrate(ctx, m, body, q=None):
        """Generate narrative: queue the record for the AI pass, which writes how it ties into the case into its description (marked as AI-written)."""
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot ask for a narrative"}
        con = _db.rw(ctx)
        try:
            try:
                r = narrative.send(con, m.group(1), str((body or {}).get("note") or ""), who.name())
            except LookupError as e:
                return 404, {"error": str(e)}
            con.commit()
            return 200, r
        finally:
            con.close()

    routes.add("POST", r"/api/entities/([0-9a-f-]{36})/narrative", narrate)
    routes.add("GET", r"/api/entities", listing)
    routes.add("POST", r"/api/entities/merge-check", merge_check)
    routes.add("POST", r"/api/entities/merge", merge_do)
    routes.add("GET", r"/api/entities/duplicates", duplicates)
    routes.add("GET", r"/api/entities/duplicate-groups", duplicate_groups)
    routes.add("POST", r"/api/entities/duplicates/dismiss", duplicates_dismiss)
    routes.add("POST", r"/api/entities/duplicates/join-aligned", join_aligned)
    routes.add("GET", r"/api/merges", merges_list)
    routes.add("POST", r"/api/merges/([0-9a-f-]{36})/undo", merge_undo)
    routes.add("GET", r"/api/entities/([0-9a-f-]{36})", detail)
