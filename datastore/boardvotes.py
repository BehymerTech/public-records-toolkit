"""Vote analytics for one board, computed from board_notes (kind=vote, with a recorded roll call). Standard library only.

Nothing is copied: the votes and ballots stay in board_notes and are read into memory per request (cached until the table changes).
All the agreement figures are on SPLIT votes, motions where the recorded positions were not all the same, because a unanimous vote
says nothing about who agrees with whom. Counts are by motion. Coincidence is not coordination.
"""
import datetime as dt
import itertools
import json
from collections import defaultdict, deque

LABEL = {"Yes": "For", "No": "Against", "Abstain": "Abstained"}
ORDER = ["For", "Against", "Abstained", "Absent"]
SLOTS = 8
_cache = {}

def short(name):
    return name.split()[-1] if name.strip() else name

def _deceased(con):
    try:
        return {r[0] for r in con.execute("SELECT entity_id FROM entity_tags WHERE tag_id='deceased' AND source!='suppressed'")}
    except Exception:
        return set()

def load(con, board_id):
    """The board's votes as {votes, order, split, members, latest, sitting, events, bands}, cached on a cheap fingerprint of the table."""
    fp = con.execute("SELECT COUNT(*), MAX(updated), SUM(LENGTH(ballots_json)) FROM board_notes WHERE board_id=?", (board_id,)).fetchone()
    try:
        fp = fp + con.execute("SELECT COUNT(*), GROUP_CONCAT(id) FROM links WHERE b_entity_id=? AND kind IN ('board member of','former board member of')", (board_id,)).fetchone()
    except Exception:
        pass                                                   # an older database without the links table
    try:
        fp = fp + con.execute("SELECT COUNT(*), GROUP_CONCAT(entity_id) FROM entity_tags WHERE tag_id='deceased' AND source!='suppressed'").fetchone()
    except Exception:
        pass
    hit = _cache.get(board_id)
    if hit and hit[0] == fp:
        return hit[1]
    votes = {}
    for r in con.execute("""SELECT id, meeting_date, meeting_type, title, body_md, mover, seconder, result, ballots_json, source_evidence, source_url, record_ref
                            FROM board_notes WHERE board_id=? AND kind='vote' ORDER BY meeting_date, rowid""", (board_id,)):
        nid, date, mtype, title, motion, mover, seconder, result, bj, ev, url, ref = r
        try:
            ballots = json.loads(bj) if bj else {}
        except ValueError:
            ballots = {}
        b = {m: t for m, t in ballots.items() if t in LABEL}
        miss = {m: "Absent" for m, t in ballots.items() if t == "Absent"}
        votes[nid] = {"id": nid, "date": date, "meeting_id": f"{date}|{mtype}", "subject": title, "motion": motion, "mover": mover, "seconder": seconder,
                      "result": result, "src": url or ev, "line": ref, "roll_recorded": 1 if ballots else 0, "b": b, "miss": miss,
                      "split": 1 if len(set(b.values())) > 1 else 0}
    when, inmeet = defaultdict(set), defaultdict(set)
    for v in votes.values():
        for m in v["b"]:
            when[m].add(dt.date.fromisoformat(v["date"]))
            inmeet[v["meeting_id"]].add(m)
    serving = {}                                    # a serving member with no ballot on a recorded roll call is "Not listed": in the same meeting, or seen within 120 days either side
    for v in votes.values():
        if not v["roll_recorded"]:
            continue
        d = dt.date.fromisoformat(v["date"])
        for m, ds in when.items():
            if m in v["b"] or m in v["miss"]:
                continue
            if (m, d) not in serving:
                serving[m, d] = any(0 < (d - x).days <= 120 for x in ds) and any(0 < (x - d).days <= 120 for x in ds)
            if m in inmeet[v["meeting_id"]] or serving[m, d]:
                v["miss"][m] = "Not listed"
    order = sorted(votes.values(), key=lambda v: (v["date"], v["id"]))
    members = {}
    for v in order:
        for m in v["b"]:
            e = members.setdefault(m, {"first": v["date"], "last": v["date"], "cast": 0})
            e["last"], e["cast"] = v["date"], e["cast"] + 1
    for i, m in enumerate(sorted(members, key=lambda n: (members[n]["first"], n))):          # a member keeps the same colour: slots follow first appearance
        members[m]["slot"] = i % SLOTS + 1
    latest = order[-1]["date"] if order else None
    sitting = {m for m, e in members.items() if e["last"] == latest} if latest else set()
    # who is sitting follows the board-member links (made by hand or derived from roll calls, see employment.py) when the board has any:
    # a member who missed the latest meeting is still a member
    from . import store as _store
    try:
        linked = {r[0] for r in con.execute("SELECT a_entity_id FROM links WHERE b_entity_id=? AND kind='board member of'", (board_id,))}
    except Exception:
        linked = set()
    if linked:
        sitting = {m for m in members if any(i in linked for i in _store.persons_named(con, m))}
    gone = _deceased(con)
    deceased = {m for m in members if gone and any(i in gone for i in _store.persons_named(con, m))} if gone else set()
    sitting -= deceased                                        # a member who has died is left out of the page; the vote totals and history keep their ballots
    events = [{"id": r[0], "date": r[1], "kind": r[2] or "board", "label": r[3], "detail": r[4], "src": r[5]} for r in
              con.execute("SELECT id, meeting_date, event_kind, title, body_md, source_url FROM board_notes WHERE board_id=? AND kind='event' ORDER BY meeting_date", (board_id,))]
    bands = [{"label": r[0], "role": r[1], "start": r[2], "end": r[3]} for r in con.execute("SELECT label, role, start, end FROM board_bands WHERE board_id=? ORDER BY start", (board_id,))]
    data = {"votes": votes, "order": order, "split": [v for v in order if v["split"]], "members": members, "latest": latest, "sitting": sitting, "deceased": deceased, "events": events, "bands": bands}
    _cache[board_id] = (fp, data)
    return data

def _members_in(D, names):
    if names:
        out = [n for n in names.split("|") if n in D["members"] and n not in D["deceased"]]
        if out:
            return out
    return sorted(D["sitting"], key=lambda n: -D["members"][n]["cast"])

def _roll(v):
    rows = [[short(m), LABEL[t]] for m, t in v["b"].items()] + [[short(m), "Absent"] for m in v["miss"]]
    return sorted(rows, key=lambda r: (ORDER.index(r[1]), r[0]))

def meta(D):
    ev = [dict(e) for e in D["events"]]
    for e in ev:
        v = next((x for x in D["order"] if x["date"] == e["date"] and x["subject"] and e["label"] and x["subject"][:40] in e["detail"]), None)
        if v:
            e["vote"] = {"id": v["id"], "subject": v["subject"], "result": v["result"], "mover": v["mover"], "seconder": v["seconder"], "ballots": _roll(v)}
    members = [{"name": n, "short": short(n), "slot": m["slot"], "first": m["first"], "last": m["last"], "ballots": m["cast"], "current": n in D["sitting"]}
               for n, m in sorted(D["members"].items(), key=lambda kv: -kv[1]["cast"]) if n not in D["deceased"]]
    return {"members": members, "first": D["order"][0]["date"] if D["order"] else None, "latest": D["latest"], "events": ev, "bands": D["bands"],
            "votes": len(D["order"]), "roll_calls": sum(v["roll_recorded"] for v in D["order"]), "split": len(D["split"])}

def _pair_rows(D, a, b):
    rows = []
    for v in D["split"]:
        x, y = v["b"].get(a), v["b"].get(b)
        if x is None or y is None:
            continue
        rows.append((v["date"], 1 if x == y else 0, 1 if {x, y} == {"Yes", "No"} else 0))
    return rows

def _quarter_mid(d):
    y, m = int(d[:4]), int(d[5:7])
    q = (m - 1) // 3
    return (dt.date(y, q * 3 + 1, 1) + dt.timedelta(days=45)).isoformat(), f"{y} Q{q + 1}"

def series(D, p):
    alive = [n for n in D["members"] if n not in D["deceased"]]
    default = max(alive, key=lambda n: D["members"][n]["cast"]) if alive else ""
    focus = p.get("focus") or default
    if focus not in D["members"]:
        raise ValueError(f"unknown member {focus}")
    metric, res = p.get("metric", "agree"), p.get("res", "r30")
    since, until = p.get("since") or (D["order"][0]["date"] if D["order"] else "0000"), p.get("until") or D["latest"]
    others = [m for m in _members_in(D, p.get("others")) if m != focus]
    minq = int(p.get("minq", 6))
    out = []
    for o in others:
        rows = _pair_rows(D, focus, o)
        idx = 1 if metric == "agree" else 2
        pts = []
        if res == "q":
            bins = defaultdict(list)
            for r in rows:
                bins[_quarter_mid(r[0])].append(r[idx])
            for (mid, label), vs in sorted(bins.items()):
                if since <= mid <= until:
                    pts.append({"d": mid, "v": (sum(vs) / len(vs)) if len(vs) >= minq else None, "n": len(vs), "k": sum(vs), "label": label})
        else:
            W = int(res[1:])
            need, win, last = max(8, W // 2), deque(maxlen=W), {}
            for r in rows:
                win.append(r[idx])
                if len(win) >= need:
                    last[r[0]] = {"d": r[0], "v": sum(win) / len(win), "n": len(win), "k": sum(win)}
            pts = [pt for d, pt in sorted(last.items()) if since <= d <= until]
        if any(pt["v"] is not None for pt in pts):
            out.append({"member": o, "short": short(o), "slot": D["members"][o]["slot"], "points": pts, "pair_votes": len(rows)})
    dens = defaultdict(lambda: [0, 0])
    for v in D["order"]:
        if v["date"] < since or v["date"] > until or not v["roll_recorded"]:
            continue
        key = _quarter_mid(v["date"])
        dens[key][0] += 1
        dens[key][1] += 1 if v["split"] else 0
    return {"focus": focus, "short": short(focus), "metric": metric, "res": res, "since": since, "until": until, "series": out,
            "bins": [{"d": mid, "label": label, "total": t, "split": s} for (mid, label), (t, s) in sorted(dens.items())]}

def matrix(D, p):
    since, until = p.get("since") or "0000", p.get("until") or "9999"
    ms = _members_in(D, p.get("members"))
    V = [v for v in D["split"] if since <= v["date"] <= until]
    cells = {}
    for a, b in itertools.permutations(ms, 2):
        s = n = o = 0
        for v in V:
            x, y = v["b"].get(a), v["b"].get(b)
            if x is None or y is None:
                continue
            n += 1; s += x == y; o += {x, y} == {"Yes", "No"}
        cells[f"{a}|{b}"] = [s, n, o]
    prof = []
    for m in ms:
        sp = wm = alone = ab = no = mv = 0
        for v in V:
            x = v["b"].get(m)
            if x is None:
                continue
            sp += 1
            if m in (v["mover"], v["seconder"]):
                mv += 1
            if x == "Abstain":
                ab += 1; continue
            tot = defaultdict(int)
            for y in v["b"].values():
                tot[y] += 1
            mine, other = tot[x], tot["No" if x == "Yes" else "Yes"]
            wm += mine > other; alone += mine == 1 and other > 0; no += x == "No"
        missed = sum(1 for v in D["order"] if since <= v["date"] <= until and m in v["miss"])
        prof.append({"missed": missed, "member": m, "short": short(m), "slot": D["members"][m]["slot"], "split": sp, "with_majority": wm, "alone": alone, "abstain": ab, "no": no, "moved": mv})
    return {"since": since, "until": until, "members": [{"name": m, "short": short(m), "slot": D["members"][m]["slot"]} for m in ms], "cells": cells, "profile": prof,
            "split_votes": len(V), "all_votes": sum(1 for v in D["order"] if since <= v["date"] <= until and v["roll_recorded"])}

def _row(v, **extra):
    return {"id": v["id"], "date": v["date"], "subject": v["subject"], "motion": (v["motion"] or "")[:240], "result": v["result"], "mover": v["mover"],
            "seconder": v["seconder"], "src": v["src"], "line": v["line"], "ballots": _roll(v), **extra}

def votes(D, p):
    a, b = p.get("a"), p.get("b")
    if a not in D["members"] or b not in D["members"]:
        raise ValueError("a and b must be member names")
    mode, since, until = p.get("mode", "opposed"), p.get("since") or "0000", p.get("until") or "9999"
    out = []
    for v in D["split"]:
        if not (since <= v["date"] <= until):
            continue
        x, y = v["b"].get(a), v["b"].get(b)
        if x is None or y is None:
            continue
        if {"opposed": {x, y} == {"Yes", "No"}, "same": x == y, "differ": x != y}.get(mode, False):
            out.append(_row(v, a=LABEL[x], b=LABEL[y]))
    return {"a": short(a), "b": short(b), "mode": mode, "total": len(out), "votes": out[-300:][::-1]}

def member(D, p):
    m, mode = p.get("m"), p.get("mode", "missed")
    if m not in D["members"]:
        raise ValueError("m must be a member name")
    since, until = p.get("since") or "0000", p.get("until") or "9999"
    inmeet = {v["meeting_id"] for v in D["order"] if m in v["b"]}
    out = []
    for v in D["order"]:
        if not (since <= v["date"] <= until):
            continue
        x = v["b"].get(m)
        if mode == "missed":
            if m not in v["miss"]:
                continue
            x = ("Absent" if v["miss"][m] == "Absent" else "Absent (not on roll call)") + (", part of meeting" if v["meeting_id"] in inmeet else ", whole meeting")
            if m in (v["mover"], v["seconder"]):
                x += " (but listed as mover or seconder: check minutes)"
        else:
            rest = [t for n, t in v["b"].items() if n != m]
            if x is None or not rest or x in rest:
                continue
            x = LABEL[x]
        out.append(_row(v, x=x))
    return {"m": m, "short": short(m), "mode": mode, "total": len(out), "meetings": len({o["src"] for o in out}), "votes": out[-400:][::-1]}

HANDLERS = {"meta": lambda D, p: meta(D), "series": series, "matrix": matrix, "votes": votes, "member": member}
