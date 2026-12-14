"""API for the Timeline page: dated events for chosen records (people, businesses, addresses, social accounts), from the series the investigator selects.

Sources: dated facts (any field), board notes about the record, actions about or to it, the events recorded on those actions, other records' facts that
point at it, and two series from the case's own history (when evidence about it was collected, when connections to it were added). Dates may be a full
day, a month or only a year; month and year dates are placed mid-period and marked approximate.
"""
import datetime, re
from . import _db

MAX_EVENTS = 3000
MAX_ENTITIES = 20
PSEUDO = {"_referenced": "Other entities that reference this one", "_board_notes": "Board notes", "_actions": "Actions", "_action_events": "Action history",
          "_evidence": "Evidence about it collected (case history)", "_links": "Connections added (case history)"}
CASE_HISTORY = {"_evidence", "_links"}        # dates of the investigation, not of the events: offered, but not ticked by default unless nothing else is dated

def evidence_about(con, ids):
    """Evidence items that the records' own facts or connections cite: [(lane_id, collected, ev_id, title)]."""
    ph = ",".join("?" * len(ids))
    rows = con.execute(f"""SELECT DISTINCT x.lane, e.collected, e.ev_id, e.title FROM (
                               SELECT entity_id lane, source_evidence ev FROM facts WHERE entity_id IN ({ph}) AND source_evidence!=''
                               UNION SELECT a_entity_id, source_evidence FROM links WHERE a_entity_id IN ({ph}) AND source_evidence!=''
                               UNION SELECT b_entity_id, source_evidence FROM links WHERE b_entity_id IN ({ph}) AND source_evidence!='') x
                           JOIN evidence e ON e.ev_id=x.ev WHERE e.collected!='' ORDER BY e.collected""", ids * 3).fetchall()
    return rows

def links_added(con, ids):
    """Connections to the records, dated by when they were added to the case: [(lane_id, created, kind, other_id, other_name, evidence)]."""
    ph = ",".join("?" * len(ids))
    return con.execute(f"""SELECT l.a_entity_id, l.created, l.kind, l.b_entity_id, o.name, l.source_evidence FROM links l JOIN entities o ON o.id=l.b_entity_id
                             WHERE l.a_entity_id IN ({ph}) AND COALESCE(l.created,'')!=''
                           UNION ALL
                           SELECT l.b_entity_id, l.created, l.kind, l.a_entity_id, o.name, l.source_evidence FROM links l JOIN entities o ON o.id=l.a_entity_id
                             WHERE l.b_entity_id IN ({ph}) AND COALESCE(l.created,'')!=''""", ids * 2).fetchall()
DATE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")

def normalize(d):
    """(iso_day, approximate) for a date string, or (None, False) when it is not a usable date."""
    m = DATE.match((d or "").strip()[:10])
    if not m:
        return None, False
    y, mo, dy = int(m.group(1)), m.group(2), m.group(3)
    try:
        if dy:
            return datetime.date(y, int(mo), int(dy)).isoformat(), False
        if mo:
            return datetime.date(y, int(mo), 15).isoformat(), True
        return datetime.date(y, 7, 1).isoformat(), True
    except ValueError:
        return None, False

def _ids(q):
    ids = [i for i in (q.get("entities") or "").split(",") if re.fullmatch(r"[0-9a-f-]{36}", i)]
    return list(dict.fromkeys(ids))[:MAX_ENTITIES]

US_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})(?:\s*\(([^)]*)\))?")
TEXT_DATES = {"filed_or_agent_effective": "filing effective", "irs_ruling_year": "IRS ruling year"}      # facts whose date sits in the value, not the date column

def dates_in(field, value):
    """[(date, what)] found in the value of a field known to carry dates in its text."""
    kind = TEXT_DATES.get(field)
    if not kind:
        return []
    out = [(f"{y}-{int(mo):02d}-{int(d):02d}", {"inc.": "incorporated"}.get((tag or "").strip(), kind)) for mo, d, y, tag in US_DATE.findall(str(value))]
    if not out and re.fullmatch(r"\d{4}", str(value).strip()):
        out = [(str(value).strip(), kind)]
    return out

def referenced(con, ids):
    """Events from entities that point at the chosen ones (a business whose filing gives this address, for instance):
    [(lane_id, date, field, text, note, evidence, entity_id, entity_name)]. Their own dated facts, plus dates held in the text of known fields."""
    ph = ",".join("?" * len(ids))
    out, seen = [], set()
    for lane, ref in con.execute(f"SELECT DISTINCT related_entity_id, entity_id FROM facts WHERE related_entity_id IN ({ph}) AND entity_id NOT IN ({ph})", ids + ids):
        name = (con.execute("SELECT name FROM entities WHERE id=?", (ref,)).fetchone() or ("",))[0]
        for field, value, date, note, ev in con.execute("SELECT field, value, date, note, source_evidence FROM facts WHERE entity_id=?", (ref,)):
            found = [(date, field, f"{field}: {value}")] if date else [(d, what, f"{what}: {d}") for d, what in dates_in(field, value)]
            for d, fld, text in found:
                if (lane, ref, d, fld) not in seen:
                    seen.add((lane, ref, d, fld)); out.append((lane, d, fld, text, note or "", ev or "", ref, name))
    return out

def register(routes, ctx):
    def fields(ctx, m, body, q=None):
        q = q or {}
        ids = _ids(q)
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        if not ids:
            con.close()
            return 200, []
        try:
            ph = ",".join("?" * len(ids))
            out = [{"field": f, "label": f, "count": n} for f, n in con.execute(
                f"SELECT field, COUNT(*) FROM facts WHERE entity_id IN ({ph}) AND date IS NOT NULL AND date!='' GROUP BY field ORDER BY COUNT(*) DESC", ids)]
            one = lambda sql: con.execute(sql, ids + ids if "OR" in sql else ids).fetchone()[0]
            counts = {
                "_referenced": len(referenced(con, ids)),
                "_board_notes": one(f"SELECT COUNT(*) FROM board_notes WHERE entity_id IN ({ph})"),
                "_actions": one(f"SELECT COUNT(*) FROM actions WHERE (subject_entity_id IN ({ph}) OR to_entity_id IN ({ph})) AND sent_date IS NOT NULL"),
                "_action_events": one(f"SELECT COUNT(*) FROM action_events WHERE action_id IN (SELECT id FROM actions WHERE subject_entity_id IN ({ph}) OR to_entity_id IN ({ph}))"),
                "_evidence": len(evidence_about(con, ids)),
                "_links": len(links_added(con, ids)),
            }
            out += [{"field": k, "label": PSEUDO[k], "count": n, **({"case_history": True} if k in CASE_HISTORY else {})} for k, n in counts.items() if n]
            return 200, out
        finally:
            con.close()

    def events(ctx, m, body, q=None):
        q = q or {}
        ids = _ids(q)
        wanted = [f for f in (q.get("fields") or "").split(",") if f]
        con = _db.ro(ctx)
        empty = {"events": [], "lanes": [], "truncated": False, "undated": 0}
        if con is None:
            return 200, empty
        if not ids or not wanted:
            con.close()
            return 200, empty
        try:
            rows = con.execute(f"SELECT id, name, type FROM entities WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
            names, types = {r[0]: r[1] for r in rows}, {r[0]: r[2] for r in rows}
            ids = [i for i in ids if i in names]
            ph = ",".join("?" * len(ids))
            evs, undated = [], 0

            def add(lane, date, series, label, note="", evidence="", link=""):
                nonlocal undated
                iso, approx = normalize(date)
                if iso is None:
                    undated += 1
                    return
                evs.append({"lane": lane, "lane_name": names[lane], "date": date, "sort": iso, "approx": approx, "series": series, "label": label, "note": note, "source_evidence": evidence, "link": link})

            facts = [f for f in wanted if not f.startswith("_")]
            if facts:
                fp = ",".join("?" * len(facts))
                for r in con.execute(f"""SELECT entity_id, date, field, value, note, source_evidence, related_entity_id FROM facts
                                         WHERE entity_id IN ({ph}) AND field IN ({fp}) AND date IS NOT NULL AND date!='' ORDER BY date LIMIT {MAX_EVENTS + 1}""", ids + facts):
                    add(r[0], r[1], r[2], r[3], r[4], r[5], "#entities/" + (r[6] or r[0]))
            if "_referenced" in wanted:
                for lane, d, fld, text, note, ev, ref, name in referenced(con, ids):
                    add(lane, d, "Referenced entities", f"{name}: {text}", note, ev, "#entities/" + ref)
            if "_board_notes" in wanted:
                for r in con.execute(f"SELECT entity_id, meeting_date, kind, title, result, source_evidence, id FROM board_notes WHERE entity_id IN ({ph}) LIMIT {MAX_EVENTS + 1}", ids):
                    add(r[0], r[1], "Board notes", r[3] or r[2], r[4], r[5], "#boards/notes")
            if "_actions" in wanted or "_action_events" in wanted:
                acts = con.execute(f"SELECT id, subject_entity_id, to_entity_id, sent_date, title, status, source_evidence FROM actions WHERE subject_entity_id IN ({ph}) OR to_entity_id IN ({ph})", ids + ids).fetchall()
                for aid, sub, to, sent, title, status, ev in acts:
                    lane = sub if sub in names else to
                    if "_actions" in wanted and sent:
                        add(lane, sent, "Actions", title, status, ev, "#triage/" + aid)
                    if "_action_events" in wanted:
                        for e in con.execute("SELECT event_date, kind, summary, source_evidence FROM action_events WHERE action_id=?", (aid,)):
                            add(lane, e[0], "Action history", f"{e[1]}: {title}", e[2], e[3], "#triage/" + aid)
            if "_evidence" in wanted:
                for lane, d, ev, title in evidence_about(con, ids):
                    add(lane, d, "Evidence collected", title or ev, "collected into the case", ev, "#evidence/" + ev)
            if "_links" in wanted:
                for lane, d, kind, other, oname, ev in links_added(con, ids):
                    add(lane, d, "Connections added", f"{kind}: {oname}", "added to the case", ev, "#entities/" + other)
            evs.sort(key=lambda e: (e["sort"], e["lane_name"]))
            truncated = len(evs) > MAX_EVENTS
            evs = evs[:MAX_EVENTS]
            return 200, {"events": evs, "lanes": [{"id": i, "name": names[i], "type": types[i]} for i in ids], "truncated": truncated, "undated": undated}
        finally:
            con.close()

    def suggest(ctx, m, body, q=None):
        """The records with the most dated facts, by type (five people, three of each other type): one-click starting points on an empty timeline."""
        con = _db.ro(ctx)
        if con is None:
            return 200, []
        try:
            rows = con.execute("""SELECT id, name, type, n FROM (
                                    SELECT e.id, e.name, e.type, COUNT(*) n, ROW_NUMBER() OVER (PARTITION BY e.type ORDER BY COUNT(*) DESC, e.name) rk
                                    FROM facts f JOIN entities e ON e.id=f.entity_id
                                    WHERE COALESCE(f.date,'') GLOB '[12][0-9][0-9][0-9]*' GROUP BY e.id)
                                  WHERE rk <= CASE type WHEN 'Person' THEN 5 ELSE 3 END
                                  ORDER BY CASE type WHEN 'Person' THEN 0 WHEN 'Business' THEN 1 WHEN 'Address' THEN 2 ELSE 3 END, n DESC, name""").fetchall()
            return 200, [{"id": r[0], "name": r[1], "type": r[2], "dated": r[3]} for r in rows]
        finally:
            con.close()

    routes.add("GET", r"/api/timeline/suggest", suggest)
    routes.add("GET", r"/api/timeline/fields", fields)
    routes.add("GET", r"/api/timeline", events)
