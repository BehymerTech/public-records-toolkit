#!/usr/bin/env python3
"""Scaffold a new connector: python3 tools/new_connector.py <jurisdiction> <name> "<title>" [--restricted]

Example: python3 tools/new_connector.py us-ca county-agendas "Example County board agendas"
Creates connectors/<jurisdiction>/<name>/ with connector.yaml, a working fetch.py that reads a synthetic fixture, and
fixtures/sample.json. Edit fetch.py to call the real source (standard library only, one request per second), keep the fixture
synthetic (invented names, example.org addresses), then run the tests. See docs/contracts/connector.md."""
import argparse, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONNECTORS = ROOT / "connectors"

YAML = '''id: {jur}-{name}
jurisdiction: {JUR}
title: {title}
tier: T1                      # T1 = the agency's own published record; T2 = a secondary compilation; T3 = unverified
sensitivity: {sens}           # normal | restricted (restricted needs the user to accept terms on every run)
fetch: python3 fetch.py
inputs:
  - {{name: from, type: date, required: true}}
  - {{name: to, type: date, required: true}}
  - {{name: fixture, type: path, required: false, note: "offline JSON; used by tests"}}
emits:
  evidence: {{type: document}}
  board_notes:
    - {{kind: event}}
polling: {{recommended: weekly, minimum: daily}}      # how often a saved config may ask this source
rate_limit: 1 req/s
terms_note: "Say what is collected and why it is public. Link the source's terms of use if it has them."
'''

FETCH = '''#!/usr/bin/env python3
"""{title}. stdin: {{"from": "YYYY-MM-DD", "to": "YYYY-MM-DD", "fixture": "optional/path.json"}}; stdout: connector JSON.
Standard library only. Space network calls at least 1 s apart and identify the toolkit in the User-Agent."""
import json, sys, time, urllib.request

BASE = "https://example.org"      # TODO: the real source

def get(path):
    time.sleep(1.0)
    req = urllib.request.Request(f"{{BASE}}/{{path}}", headers={{"Accept": "application/json", "User-Agent": "public-records-toolkit connector {jur}-{name}"}})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def main():
    args = json.load(sys.stdin)
    data = json.load(open(args["fixture"])) if args.get("fixture") else get("TODO")      # TODO: build the real request from from/to
    items = [m for m in data["meetings"] if args["from"] <= m["date"] <= args["to"]]
    json.dump({{
        "evidence": {{"title": "{title}: " + args["from"] + " to " + args["to"], "type": "document", "tier": "T1",
                     "source_location": BASE, "collected": time.strftime("%Y-%m-%d"),
                     "content_md": "# {title}\\n\\n" + "\\n".join(f"- {{m['date']}}: {{m['title']}}" for m in items),
                     "originals": [{{"filename": "source.json", "text": json.dumps(data, indent=1)}}]}},
        "facts": [],
        "board_notes": [{{"kind": "event", "meeting_date": m["date"], "record_ref": m["date"] + ":" + m["title"], "title": m["title"]}} for m in items],
    }}, sys.stdout)

if __name__ == "__main__":
    main()
'''

FIXTURE = '{\n "meetings": [\n  {"date": "2025-03-04", "title": "Example Board regular meeting"},\n  {"date": "2025-03-18", "title": "Example Board work session"}\n ]\n}\n'

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("jurisdiction", help="e.g. us, us-oh, us-ca (lowercase)")
    ap.add_argument("name", help="e.g. county-agendas (lowercase, hyphens)")
    ap.add_argument("title")
    ap.add_argument("--restricted", action="store_true")
    ap.add_argument("--out", default=str(CONNECTORS), help="connectors folder (default: this repository)")
    a = ap.parse_args()
    for label, v in (("jurisdiction", a.jurisdiction), ("name", a.name)):
        if not re.fullmatch(r"[a-z][a-z0-9-]*", v):
            sys.exit(f"{label} must be lowercase letters, digits and hyphens")
    out = Path(a.out)
    d = out / (a.jurisdiction.split("-", 1)[1] if "-" in a.jurisdiction else a.jurisdiction) / a.name      # us-oh -> oh/<name>; us -> us/<name>
    if d.exists():
        sys.exit(f"{d} already exists")
    (d / "fixtures").mkdir(parents=True)
    fmt = dict(jur=a.jurisdiction, JUR=a.jurisdiction.upper(), name=a.name, title=a.title, sens="restricted" if a.restricted else "normal")
    (d / "connector.yaml").write_text(YAML.format(**fmt))
    (d / "fetch.py").write_text(FETCH.format(**fmt)); (d / "fetch.py").chmod(0o755)
    (d / "fixtures" / "sample.json").write_text(FIXTURE)
    print(f"created {d}\nnext: edit fetch.py, then run:\n  python3 -m runner.run {d} --case <case folder> --input from=2025-03-01 --input to=2025-03-31 --input fixture={d}/fixtures/sample.json\n"
          "and add a test in tests/, a row in docs/coverage.md, and mention the connector in README.md")

if __name__ == "__main__":
    main()
