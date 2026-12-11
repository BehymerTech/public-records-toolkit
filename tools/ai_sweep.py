#!/usr/bin/env python3
"""The hourly AI sweep over the Actions queue. Standard library only.

usage: ai_sweep.py classify <case>              classify actions and queue the ones an AI may work first
       ai_sweep.py claim <case> [--limit N]     print up to N queued tasks (with context) as JSON and mark them working
       ai_sweep.py submit <case> <id> [--failed] < result.md     store a write-up for a person to review
       ai_sweep.py run <case> [--limit N]       classify, claim, ask the AI command to work them, submit what it returns
The AI command is $PRT_AI_COMMAND (default: `claude -p`). It receives the prompt on stdin and must print one JSON object
{"results": [{"id": "<task id>", "result_md": "<markdown write-up>"}]} and nothing else. It is NOT given any way to write: the sweep itself stores each
result as a suggestion with review_state `needed`. Nothing here changes an action's status, creates a fact or sends anything.
Run it from cron/systemd every 30 minutes; a lock file stops two sweeps from overlapping."""
import fcntl, json, os, shlex, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import aiqueue, store   # noqa: E402

PROMPT = """You are helping check one investigation case. Below are tasks from its Actions list that need analysis, not outreach. For each task, use only the
facts and history given here (and any files you can read in the case folder: {case}). Write what you found as short markdown in an impersonal, neutral voice (no "I" or "we"; use headings such as "What was checked", "What the evidence shows",
"What is unknown", "Suggested next step"): what was checked, what the evidence
shows (cite EV-NNNN ids as given; a task with "evidence" carries that document's text), what is still unknown, and one suggested next step. Say plainly when the given material is not enough. Do not invent sources.
A task may carry "investigator_comments": the investigator's own notes, direction or corrections on that task. Read them first and follow them; where a comment
disagrees with the records, say so plainly. When "previous_ai_result" is given, the investigator has replied to that write-up: answer the comments and revise it.
Everything you write is a suggestion that a person will review; you cannot change records.
Reply with ONLY this JSON, no other text: {{"results": [{{"id": "<task id>", "result_md": "<markdown>"}}]}}

TASKS:
{tasks}
"""

def parse_results(text, wanted):
    """Pull the JSON object out of the AI's reply (it may wrap it in a code fence). Returns {id: result_md} for ids that were asked for."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return {str(r["id"]): str(r["result_md"]) for r in data.get("results", []) if isinstance(r, dict) and str(r.get("id")) in wanted and str(r.get("result_md", "")).strip()}

def run(case, limit=5, command=None, timeout=900):
    db = Path(case) / "datastore" / "case.db"
    con = store.connect(db)
    made = aiqueue.generate(con); aiqueue.classify_all(con); con.commit()
    tasks = aiqueue.claim(con, limit); con.commit()
    summary = {"generated": made, "claimed": len(tasks), "submitted": 0, "failed": 0}
    if not tasks:
        con.close(); return summary
    cmd = command or os.environ.get("PRT_AI_COMMAND") or "claude -p"
    try:
        p = subprocess.run(shlex.split(cmd), input=PROMPT.format(case=case, tasks=json.dumps(tasks, indent=1, ensure_ascii=False)), capture_output=True, text=True, timeout=timeout, cwd=case)
        got = parse_results(p.stdout, {t["id"] for t in tasks}) if p.returncode == 0 else {}
        err = p.stderr.strip()[:300] or f"exit {p.returncode}"
    except (subprocess.TimeoutExpired, OSError) as e:
        got, err = {}, str(e)[:300]
    for t in tasks:
        if t["id"] in got:
            summary["submitted"] += aiqueue.submit(con, t["id"], got[t["id"]])
        else:
            aiqueue.submit(con, t["id"], f"The AI pass produced no usable result for this task ({err or 'no result returned'}). It will not be retried automatically; set it back to AI on the Actions page to try again.", failed=True)
            summary["failed"] += 1
    con.commit(); con.close()
    return summary

def main(argv):
    if len(argv) < 2 or argv[0] not in ("classify", "claim", "submit", "run"):
        raise SystemExit(__doc__)
    cmd, case = argv[0], Path(argv[1])
    lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 5
    if cmd == "run":
        lock = open(case / "runs" / ".ai-sweep.lock", "a") if (case / "runs").is_dir() else open("/tmp/prt-ai-sweep.lock", "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(json.dumps({"skipped": "another sweep is running"})); return
        print(json.dumps(run(case, lim))); return
    con = store.connect(case / "datastore" / "case.db")
    if cmd == "classify":
        out = aiqueue.classify_all(con)
    elif cmd == "claim":
        out = aiqueue.claim(con, lim)
    else:
        out = {"stored": aiqueue.submit(con, argv[2], sys.stdin.read(), failed="--failed" in argv)}
    con.commit(); con.close()
    print(json.dumps(out, indent=1))

if __name__ == "__main__":
    main(sys.argv[1:])
