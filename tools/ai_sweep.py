#!/usr/bin/env python3
"""The hourly AI sweep over the Actions queue. Standard library only.

usage: ai_sweep.py classify <case>              classify actions and queue the ones an AI may work first
       ai_sweep.py claim <case> [--limit N]     print up to N queued tasks (with context) as JSON and mark them working
       ai_sweep.py claim <case> --ids REF[,REF]  take exactly these tasks (refs like DOC-EV-0514, or ids), queued or not
       ai_sweep.py submit <case> <id> [--failed] [--proposals FILE.json] < result.md     store a write-up for a person to review;
                                                  FILE.json is a list of proposals (facts, links, findings, as below), checked like the sweep's own
       ai_sweep.py run <case> [--limit N]       classify, claim, ask the AI command to work them, submit what it returns
       ai_sweep.py queue <case> --unreviewed | --ids EV-nnnn[,EV-nnnn] [--note TEXT]
                                                queue a full review (DOC- task) of evidence items: every item the AI pass has never reviewed, or these
       ai_sweep.py prompt <case>                print the whole prompt as this case sends it, with an invented task
       ai_sweep.py test <case>                  send that invented task to the model and check the reply; changes nothing
The AI command is $PRT_AI_COMMAND, or `command:` in the case's config/ai.yaml (default: `claude -p` allowed to read the case's files and to run tools/case_query.py, the read-only case search; see default_command). It receives the prompt on stdin and must print one JSON object
{"results": [{"id": "<task id>", "result_md": "<markdown write-up>"}]} and nothing else. It is NOT given any way to write: the sweep itself stores each
result as a suggestion with review_state `needed`. Nothing here changes an action's status or sends anything. A result may carry "proposals" (facts and links, each backed by an exact quote from an evidence item); datastore/enrich.py checks them and records only the high-confidence ones that verify.
Run it from cron/systemd every 30 minutes; a lock file stops two sweeps from overlapping."""
import datetime, fcntl, json, shlex, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import aiprompt, aiqueue, enrich, store   # noqa: E402

PROMPT = aiprompt.INSTRUCTIONS + "\n" + aiprompt.FIXED          # the standard prompt (datastore/aiprompt.py); a case may have its own instructions
build_prompt, default_command, TOOL = aiprompt.build, aiprompt.default_command, aiprompt.TOOL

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

def parse_proposals(text, wanted):
    """{id: [proposal dicts]} from the same reply (anything malformed is simply left out)."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return {}
    return {str(r["id"]): [x for x in r["proposals"] if isinstance(x, dict)] for r in data.get("results", []) if isinstance(r, dict) and str(r.get("id")) in wanted and isinstance(r.get("proposals"), list)}

def run(case, limit=5, command=None, timeout=1800):
    db = Path(case) / "datastore" / "case.db"
    con = store.connect(db)
    made = aiqueue.generate(con); aiqueue.classify_all(con); con.commit()
    tasks = aiqueue.claim(con, limit); con.commit()
    summary = {"generated": made, "claimed": len(tasks), "submitted": 0, "failed": 0}
    if not tasks:
        con.close(); return summary
    from datastore import enrich
    cfg = enrich.settings(case)
    cmd = command or aiprompt.command(case)[0]
    try:
        p = subprocess.run(shlex.split(cmd), input=build_prompt(case, tasks, cfg["fields"]), capture_output=True, text=True, timeout=timeout, cwd=case)
        got = parse_results(p.stdout, {t["id"] for t in tasks}) if p.returncode == 0 else {}
        props = parse_proposals(p.stdout, set(got)) if got else {}
        err = p.stderr.strip()[:300] or f"exit {p.returncode}"
        if len(got) < len(tasks):                                         # keep what the AI said, so a failure can be understood
            keep = Path(case) / "runs" / "ai-sweep-failed"
            keep.mkdir(parents=True, exist_ok=True)
            f = keep / (datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".txt")
            f.write_text(f"exit {p.returncode}\n--- stderr ---\n{p.stderr}\n--- stdout ---\n{p.stdout}")
            err += f"; output kept in runs/ai-sweep-failed/{f.name}"
    except (subprocess.TimeoutExpired, OSError) as e:
        got, props, err = {}, {}, str(e)[:300]
    for t in tasks:
        if t["id"] in got:
            summary["submitted"] += aiqueue.submit(con, t["id"], got[t["id"]], proposals=props.get(t["id"]), cfg=cfg)
        else:
            aiqueue.submit(con, t["id"], f"The AI pass produced no usable result for this task ({err or 'no result returned'}). It will not be retried automatically; set it back to AI on the Actions page to try again.", failed=True)
            summary["failed"] += 1
    con.commit(); con.close()
    return summary

def main(argv):
    if len(argv) < 2 or argv[0] not in ("classify", "claim", "submit", "run", "queue", "prompt", "test"):
        raise SystemExit(__doc__)
    cmd, case = argv[0], Path(argv[1])
    lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 5
    if cmd == "prompt":
        print(build_prompt(case, [dict(aiprompt.TEST_TASK)], enrich.settings(case)["fields"])); return
    if cmd == "test":
        r = aiprompt.test(case)
        for x in r["steps"]:
            print(("ok    " if x["ok"] else "FAIL  " if x["needed"] else "note  ") + x["name"] + (": " + x["detail"] if x["detail"] else ""))
        print(f"{'The model works with the AI pass' if r['ok'] else 'The model does not work with the AI pass yet'} ({r['seconds']} seconds)")
        raise SystemExit(0 if r["ok"] else 1)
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
    elif cmd == "queue":
        ids = [x.strip().upper() for x in argv[argv.index("--ids") + 1].split(",") if x.strip()] if "--ids" in argv else None
        if ids is None and "--unreviewed" not in argv:
            raise SystemExit("queue: give --unreviewed or --ids")
        note = argv[argv.index("--note") + 1] if "--note" in argv else ""
        out = aiqueue.queue_reviews(con, ids, note=note, actor="ai-sweep")
    elif cmd == "claim":
        ids = [x.strip() for x in argv[argv.index("--ids") + 1].split(",") if x.strip()] if "--ids" in argv else None
        out = aiqueue.claim(con, lim, refs=ids)
    else:
        props = None
        if "--proposals" in argv:
            props = json.loads(Path(argv[argv.index("--proposals") + 1]).read_text())
            props = props.get("proposals", props) if isinstance(props, dict) else props
            if not isinstance(props, list):
                raise SystemExit("--proposals: the file must hold a list of proposals")
        tid = argv[2]
        row = con.execute("SELECT id FROM actions WHERE ref=? OR id=?", (tid, tid)).fetchone()
        out = {"stored": aiqueue.submit(con, row[0] if row else tid, sys.stdin.read(), failed="--failed" in argv, proposals=props, cfg=enrich.settings(case))}
        if props is not None and out["stored"]:
            out["proposals"] = dict(con.execute("SELECT status, COUNT(*) FROM ai_enrichments WHERE action_id=? GROUP BY status", (row[0] if row else tid,)).fetchall())
    con.commit(); con.close()
    print(json.dumps(out, indent=1))

if __name__ == "__main__":
    main(sys.argv[1:])
