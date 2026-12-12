#!/usr/bin/env python3
"""Web capture job. stdin: {"case_dir", "url", "entity_id"?, "title"?, "render"?}; stdout: JSON summary. The work is datastore/capture.py (shared with the Capture buttons)."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

def main():
    a = json.load(sys.stdin)
    from datastore import capture
    try:
        r = capture.run(a["case_dir"], a.get("url", ""), a.get("entity_id", ""), a.get("title", ""), render=a.get("render") or "auto")
    except ValueError as e:
        raise SystemExit(str(e))
    print(json.dumps({"summary": r["summary"], "status": r["status"], "ev_id": r.get("ev_id", ""), "warning": r.get("warning", "")}))

if __name__ == "__main__":
    main()
