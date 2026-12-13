#!/usr/bin/env python3
"""Browser crawl job. stdin: {"case_dir", "url", "profile"?, "entity_id"?}; stdout: JSON summary. The work is datastore/browsersvc.py (the crawl) and datastore/socialcap.py (filing)."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

def main():
    a = json.load(sys.stdin)
    from datastore import browsersvc, socialcap
    case, url = a["case_dir"], a.get("url", "")
    try:
        profile = a.get("profile") or browsersvc.profile_for(case, url)
        if not profile:
            raise ValueError("no saved login for this site: sign in to it under Workflows > Browser capture first")
        wacz = browsersvc.crawl(case, profile, url)
        r = socialcap.ingest_wacz(case, url, wacz, entity_id=a.get("entity_id", ""))
    except ValueError as e:
        raise SystemExit(str(e))
    print(json.dumps({"summary": r["summary"], "ev_id": r["ev_id"], "status": "filed"}))

if __name__ == "__main__":
    main()
