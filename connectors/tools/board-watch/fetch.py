#!/usr/bin/env python3
"""Board watch job. stdin: {"case_dir", "watch", "limit"?, "fixture"?}; stdout: JSON summary.
1. runs the watch's portal connector (us/boarddocs or us/diligent-community) for meetings from the watch's start date (or 45 days back,
   once it has run) to 60 days ahead, with attachments, passing the fingerprints of meetings already filed so only new or amended ones are filed;
2. searches the text of what was filed for the case's saved names and words (datastore/boardwatch.py) and opens a Triage sub-task per
   meeting with new mentions. Standard library only."""
import datetime as dt, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
RECHECK_DAYS = 45

def main():
    a = json.load(sys.stdin)
    from datastore import boardwatch, store
    from runner import run as runner
    case = Path(a["case_dir"])
    db = case / "datastore" / "case.db"
    con = store.connect(db)
    try:
        w = boardwatch.get(con, str(a.get("watch") or ""))
        if w is None:
            raise SystemExit(f"no board watch named {a.get('watch')!r}: create it on Collect > Board watch")
        known = boardwatch.known(con, w["id"])
        n_terms = len(boardwatch.terms(con, active_only=True))
    finally:
        con.close()
    today = dt.date.today()
    start = w["start"] if not w["checked"] else max(w["start"], (today - dt.timedelta(days=RECHECK_DAYS)).isoformat())
    inputs = {"from": start, "to": (today + dt.timedelta(days=60)).isoformat(), "attachments": "yes", "pay": "known", "known": json.dumps(known),
              "limit": max(1, min(int(a.get("limit") or 6), 25))}
    if w["platform"] == "boarddocs":
        inputs.update(site=w["site"], committee=w["committee"])
    else:
        inputs.update(base_url=w["site"])
        inputs.pop("limit")
    if a.get("fixture"):
        inputs["fixture"] = a["fixture"]
    res = runner.run(ROOT / "connectors" / boardwatch.PLATFORMS[w["platform"]], case, inputs)
    con = store.connect(db)
    try:
        if res.get("unchanged") or not res.get("ev_id"):
            out = {"watch": w["name"], "filed": "", "meetings": 0, "new_hits": 0, "tasks": [], "summary": "no new or amended meeting"}
        else:
            r = boardwatch.record_run(con, w, res["ev_id"], res["folder"])
            out = {"watch": w["name"], "filed": res["ev_id"], **r,
                   "summary": f"{r['meetings']} meeting{'s' if r['meetings'] != 1 else ''} filed as {res['ev_id']} with {r['files']} attachment{'s' if r['files'] != 1 else ''}; "
                              f"{r['new_hits']} new mention{'s' if r['new_hits'] != 1 else ''} of the case's {n_terms} saved search{'es' if n_terms != 1 else ''}"
                              + (f" (Triage {', '.join(r['tasks'])})" if r["tasks"] else "")}
        boardwatch.finish(con, w["id"], out["summary"])
        con.commit()
    finally:
        con.close()
    print(json.dumps(out))

if __name__ == "__main__":
    main()
