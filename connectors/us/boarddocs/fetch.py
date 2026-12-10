#!/usr/bin/env python3
"""BoardDocs connector (v0.1). stdin: {"site", "committee", "from", "to", "limit"?, "fixture"?}; stdout: connector JSON.
Lists the public meetings for a committee in a date range and saves each meeting's detailed agenda (raw HTML plus plain text).
Emits one board note per meeting. It does not parse votes. Standard library only; requests spaced 1 s apart."""
import datetime as dt, html, http.cookiejar, json, re, sys, time, urllib.parse, urllib.request

UA = "Mozilla/5.0 public-records-toolkit connector us-boarddocs"

def opener():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

def request(op, url, data=None):
    time.sleep(1.0)
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    with op.open(req, timeout=120) as r:
        return r.read().decode("utf-8", "replace")

def to_text(h):
    h = re.sub(r"(?s)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"</(tr|p|div|li|h\d)>", "\n", h, flags=re.I)
    return re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))

def collect(a):
    site = a["site"].rstrip("/")
    if not site.startswith("https://"):
        raise SystemExit("site must be https")
    lo, hi = a["from"].replace("-", ""), a["to"].replace("-", "")
    op = opener()
    request(op, site + "/Public?open")
    meetings = json.loads(request(op, site + "/BD-GetMeetingsList?open", {"current_committee_id": a["committee"]}))
    meetings = [m for m in meetings if m.get("numberdate") and m.get("unique") and lo <= m["numberdate"] <= hi]
    meetings.sort(key=lambda m: m["numberdate"])
    limit = int(a.get("limit") or 10)
    agendas = {}
    for m in meetings[:limit]:
        agendas[m["unique"]] = request(op, f"{site}/PRINT-AgendaDetailed?open&id={m['unique']}")
    return {"site": site, "committee": a["committee"], "from": a["from"], "to": a["to"], "meetings": meetings, "agendas": agendas,
            "truncated": max(0, len(meetings) - limit)}

def iso(numberdate):
    return f"{numberdate[:4]}-{numberdate[4:6]}-{numberdate[6:]}"

def build(c, collected):
    notes, originals, texts, rows = [], [], [], []
    for m in c["meetings"]:
        day = iso(m["numberdate"])
        got = m["unique"] in c["agendas"]
        text = to_text(c["agendas"][m["unique"]]) if got else ""
        if got:
            originals.append({"filename": f"agenda-{m['numberdate']}-{m['unique']}.html", "text": c["agendas"][m["unique"]]})
            texts.append({"filename": f"agenda-{m['numberdate']}-{m['unique']}.txt", "text": text})
        body = [f"- Meeting: {m.get('name', '')}", f"- Agenda text saved: {'yes (' + str(len(text)) + ' characters)' if got else 'no (over the per-run limit)'}"]
        notes.append({"kind": "event", "meeting_date": day, "meeting_type": m.get("name", ""), "title": m.get("name", "") or day,
                      "body_md": "\n".join(body) + f"\n\n_Checked {collected}._", "record_ref": f"boarddocs:{m['unique']}",
                      "source_url": f"{c['site']}/PRINT-AgendaDetailed?open&id={m['unique']}"})
        rows.append(f"| {day} | {m.get('name', '')} | {'yes' if got else 'no'} |")
    originals.insert(0, {"filename": "meetings.json", "text": json.dumps({k: c[k] for k in ("site", "committee", "from", "to", "meetings")}, indent=1, sort_keys=True)})
    md = (f"# BoardDocs meetings {c['from']} to {c['to']}\n\nSource: {c['site']} (public). Collected {collected}.\n\n"
          "| Date | Meeting | Agenda text saved |\n|---|---|---|\n" + "\n".join(rows) + "\n")
    if c.get("truncated"):
        md += f"\n{c['truncated']} more meeting(s) in range were not fetched (per-run limit). Re-run with a narrower range.\n"
    return {"evidence": {"title": f"BoardDocs agendas {c['from']} to {c['to']}", "type": "document", "tier": "T1", "source_location": c["site"],
                         "collected": collected, "content_md": md, "originals": originals, "text": texts},
            "facts": [], "board_notes": notes}

def main():
    a = json.load(sys.stdin)
    c = json.load(open(a["fixture"])) if a.get("fixture") else collect(a)
    print(json.dumps(build(c, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
