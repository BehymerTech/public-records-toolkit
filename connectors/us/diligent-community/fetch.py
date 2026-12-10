#!/usr/bin/env python3
"""Diligent Community connector (v0.1). stdin: {"base_url", "from", "to", "fixture"?}; stdout: connector JSON.
Collects the public meeting list and each meeting's document list, and emits one board note per meeting that says
what is posted (agenda, minutes, packet). Standard library only; requests are spaced 1 s apart.
Live endpoints used (public, unauthenticated): /Services/MeetingsService.svc/meetings?from=&to= and
/Services/MeetingsService.svc/meetings/<id>/meetingDocuments. The document-list field names are read
defensively. Verified against a live portal on 2026-12-09: the list is {"Documents": [{Name/Title, DocumentType (int; 1 = agenda),
Format, Html, AgendaCover, ...}]}. The numeric type for minutes has not been seen yet, so minutes are detected by "minute" in the
document name or type label. The raw response (including inline agenda HTML) is kept as the evidence original."""
import datetime as dt, json, sys, time, urllib.parse, urllib.request

def get(base, path, **params):
    time.sleep(1.0)
    url = f"{base.rstrip('/')}/Services/MeetingsService.svc/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "public-records-toolkit connector us-diligent-community"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def pick(d, *keys):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return ""

def collect(args):
    base = args["base_url"]
    if not base.startswith("https://"):
        raise SystemExit("base_url must be https")
    meetings = get(base, "meetings", **{"from": args["from"], "to": args["to"]})
    docs = {}
    for m in meetings:
        try:
            docs[str(m["Id"])] = get(base, f"meetings/{m['Id']}/meetingDocuments")
        except Exception as e:
            docs[str(m["Id"])] = {"error": str(e)}
    return {"base_url": base, "from": args["from"], "to": args["to"], "meetings": meetings, "documents": docs}

DOC_TYPES = {"1": "Agenda"}   # verified against a live portal; other numeric types are reported as "type N"

def doc_label(d):
    t = pick(d, "TypeName", "DocumentTypeName")
    if t:
        return str(t)
    n = str(pick(d, "DocumentType", "Type"))
    return DOC_TYPES.get(n, f"type {n}" if n else "")

def doc_rows(raw):
    items = raw if isinstance(raw, list) else (raw.get("Documents") or raw.get("documents") or []) if isinstance(raw, dict) else []
    return [{"name": str(pick(d, "Name", "Title", "DocumentName")), "type": doc_label(d), "format": str(d.get("Format", "")), "id": str(pick(d, "Id", "DocumentId"))}
            for d in items if isinstance(d, dict)]

def build(c, collected):
    notes = []
    for m in sorted(c["meetings"], key=lambda x: x.get("MeetingDate", "")):
        rows = doc_rows(c["documents"].get(str(m["Id"]), []))
        minutes = [r for r in rows if "minute" in (r["name"] + " " + r["type"]).lower()]
        lines = [f"- Location: {m.get('MeetingLocation') or 'n/a'}; time: {m.get('MeetingTime') or 'n/a'}",
                 f"- Published on the portal: {'yes' if m.get('Published') else 'no'}",
                 f"- Documents posted: {len(rows)}" + ("" if not rows else " (" + "; ".join(f"{r['name']} [{r['type']}]" for r in rows) + ")"),
                 f"- **Minutes posted: {'yes' if minutes else 'no'}**"]
        notes.append({"kind": "event", "meeting_date": m["MeetingDate"], "meeting_type": m.get("MeetingTypeName", ""),
                      "title": m.get("CleanName") or m.get("Name", ""), "body_md": "\n".join(lines) + f"\n\n_Checked {collected}._",
                      "record_ref": f"diligent:{m['Id']}"})
    table = ["| Date | Meeting | Published | Documents | Minutes posted |", "|---|---|---|---|---|"]
    for n, m in zip(notes, sorted(c["meetings"], key=lambda x: x.get("MeetingDate", ""))):
        rows = doc_rows(c["documents"].get(str(m["Id"]), []))
        table.append(f"| {m['MeetingDate']} | {n['title']} | {'yes' if m.get('Published') else 'no'} | {len(rows)} | {'yes' if any('minute' in (r['name'] + r['type']).lower() for r in rows) else 'no'} |")
    return {"evidence": {"title": f"Diligent Community meeting schedule {c['from']} to {c['to']}", "type": "document", "tier": "T1",
                         "source_location": c["base_url"], "collected": collected,
                         "content_md": f"# Meeting schedule {c['from']} to {c['to']}\n\nSource: {c['base_url']} (public meeting feed). Collected {collected}.\n\n" + "\n".join(table) + "\n",
                         "originals": [{"filename": "meetings.json", "text": json.dumps(c, indent=1, sort_keys=True)}]},
            "facts": [], "board_notes": notes}

def main():
    args = json.load(sys.stdin)
    c = json.load(open(args["fixture"])) if args.get("fixture") else collect(args)
    print(json.dumps(build(c, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
