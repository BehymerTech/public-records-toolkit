#!/usr/bin/env python3
"""The deterministic end of the social-capture skill. Standard library only.

usage: social_capture.py queue  <case> --url URL [--entity ID]     hand a page to the AI pass (Triage task CAP-n)
       social_capture.py plan   <case> --url URL                   JSON: platform, last capture, where to stop scrolling, staging folder
       social_capture.py check  --harvest FILE                     is this harvest usable (signed in, not a login wall, not empty)
       social_capture.py ingest <case> --url URL --harvest FILE [--wacz FILE] [--entity ID] [--task CAP-n]
                                                                   file the .wacz and the report as evidence, record what is new, propose links
       social_capture.py status <case> --url URL                   the capture history of a page and when it was last captured
Exit status 1 with the reason on stderr when something cannot be done."""
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import capture, socialcap as social, store   # noqa: E402

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("queue", "plan", "check", "ingest", "status"))
    ap.add_argument("case", nargs="?")
    ap.add_argument("--url"); ap.add_argument("--entity", default=""); ap.add_argument("--harvest"); ap.add_argument("--wacz"); ap.add_argument("--task", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            probs = social.check_harvest(json.loads(Path(a.harvest).read_text()))
            print(json.dumps({"usable": not probs, "problems": probs}, indent=1)); return 1 if probs else 0
        case = Path(a.case)
        if a.cmd == "ingest":
            print(json.dumps(social.ingest(case, a.url, a.harvest, wacz=a.wacz, entity_id=a.entity, task_ref=a.task, actor="social-capture"), indent=1)); return 0
        con = store.connect(case / "datastore" / "case.db")
        try:
            if a.cmd == "queue":
                print(json.dumps(social.queue_capture(con, a.url, "queued by hand", a.entity or None))); return 0
            if a.cmd == "plan":
                print(json.dumps(social.plan(con, case, a.url), indent=1)); return 0
            print(json.dumps({"last_capture": social.last_capture(con, a.url), "history": capture.history(con, url=a.url, limit=20)}, indent=1, default=str)); return 0
        finally:
            con.close()
    except (ValueError, OSError) as e:
        print(f"social_capture: {e}", file=sys.stderr); return 1

if __name__ == "__main__":
    sys.exit(main())
