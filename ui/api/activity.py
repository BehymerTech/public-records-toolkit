"""API for the Activity page: one log of what ran and what was processed.

Sources: the connector run history (runs/runs.jsonl: runs started from the page or by the schedule, jobs included), the dropbox pipeline log
(one row per file taken through a workflow), and evidence items created by a connector run outside those (for example from the command line),
read from each item's source.json. Newest first.

"Still failing" (the dashboard's count, and the Outcome filter of that name): a failure that nothing has replaced. A connector's failure
counts only while it is that connector's latest run and its settings still exist (a later successful run, or deleting or renaming the
connector, clears it); a dropbox file's failure counts only while it is that file's latest outcome (filing it again clears it).
"""
import json
from runner import pipeline
from . import _db

MAX_ROWS = 500

def all_rows(ctx):
    """Every logged run, newest last: connector runs, dropbox files, and evidence a connector filed directly."""
    rows, covered = [], set()
    log = ctx.case_dir / "runs" / "runs.jsonl"
    if log.exists():
        for line in log.read_text().splitlines()[-2000:]:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            r = j.get("result") or {}
            ev = r.get("ev_id", "") if isinstance(r, dict) else ""
            if ev:
                covered.add(ev)
            what = ""
            if isinstance(r, dict):
                what = r.get("summary") or (f"{r.get('facts', 0)} fact(s)" + (f", {r['board_notes']} board note(s)" if r.get("board_notes") else "") if ev else "")
            rows.append({"when": j.get("finished") or j.get("started") or "", "kind": "Connector run", "what": j.get("config", ""), "status": j.get("status", ""),
                         "ev_id": ev, "detail": j.get("error") or what})
    for e in pipeline.events(ctx.case_dir, 5000):
        if e.get("stage") == "*" and e.get("status") in ("done", "error", "failed", "duplicate", "unpacked"):
            if e.get("ev_id"):
                covered.add(e["ev_id"])
            rows.append({"when": e.get("ts", ""), "kind": "Dropbox", "what": e.get("file", ""), "status": e.get("status", ""), "ev_id": e.get("ev_id", ""), "detail": e.get("message", "")})
    con = _db.ro(ctx)
    if con is not None:
        try:
            for ev, title, collected, folder in con.execute("SELECT ev_id, title, collected, folder FROM evidence ORDER BY ev_id DESC LIMIT 600"):
                if ev in covered:
                    continue
                try:
                    src = json.loads((ctx.case_dir / folder / "source.json").read_text())
                except (OSError, ValueError):
                    continue
                if src.get("connector"):
                    rows.append({"when": collected or "", "kind": "Connector run (direct)", "what": src["connector"], "status": "done", "ev_id": ev, "detail": title})
        finally:
            con.close()
    return rows


BAD = ("failed", "error")


def still_failing(ctx, rows, since=""):
    """The failures nothing has replaced since: see the module notes. since: an ISO date; older failures are left out."""
    latest = {}
    for r in sorted(rows, key=lambda r: r["when"]):
        if r["kind"] in ("Connector run", "Dropbox") and r["what"]:
            latest[(r["kind"], r["what"])] = r
    cfg = ctx.case_dir / "config" / "connectors"
    out = []
    for r in rows:
        if r["status"] not in BAD or r["when"][:10] < since:
            continue
        if r["what"] and latest.get((r["kind"], r["what"])) is not r:
            continue
        if r["kind"] == "Connector run" and r["what"] and not (cfg / f"{r['what']}.yaml").exists():
            continue
        out.append(r)
    return out


def register(routes, ctx):
    def activity(ctx, m, body, q=None):
        q = q or {}
        rows = all_rows(ctx)
        kinds = sorted({r["kind"] for r in rows})
        if q.get("kind"):
            rows = [r for r in rows if r["kind"] == q["kind"]]
        if q.get("status") == "still-failing":
            rows = still_failing(ctx, rows)
        elif q.get("status"):
            rows = [r for r in rows if r["status"] == q["status"]]
        if q.get("q"):
            t = q["q"].lower()
            rows = [r for r in rows if t in (r["what"] + " " + r["detail"] + " " + r["ev_id"]).lower()]
        rows.sort(key=lambda r: r["when"], reverse=True)
        return 200, {"rows": rows[:MAX_ROWS], "total": len(rows), "kinds": kinds}

    routes.add("GET", r"/api/activity", activity)
