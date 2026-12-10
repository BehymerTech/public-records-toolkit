#!/usr/bin/env python3
"""CivicClerk connector. stdin: {"site", "since", "category"?, "max_files"?, "fixture"?}; stdout: connector JSON.
API (verified live 2026-12-10 against a public portal, anonymous): GET https://<site>.api.civicclerk.com/v1/Events with OData
$filter/$orderby/$top/$skip. The server returns at most 15 events per page whatever $top says, so paging follows the rows received.
Each event carries publishedFiles [{fileId, type (Agenda | Agenda Packet | Minutes ...), name, url, publishOn}]; a file downloads from
/v1/Meetings/GetMeetingFileStream(fileId=<id>,plainText=false). Standard library only; requests 1 s apart."""
import base64, datetime as dt, json, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
TIMEOUT, MAX_EVENTS, MAX_BYTES = 60, 600, 40_000_000

def api(site):
    return f"https://{site}.api.civicclerk.com/v1"

def fetch(url, raw=False):
    time.sleep(1.0)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "*/*" if raw else "application/json", "User-Agent": UA}), timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
            return data if raw else json.loads(data.decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"CivicClerk answered HTTP {e.code} for {url.split('?')[0]}" + (" (check the site name)" if e.code == 404 else " (this portal may require sign-in or block automated calls)" if e.code in (401, 403) else ""))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise SystemExit(f"CivicClerk request failed for {url.split('?')[0]}: {e}")

def file_url(site, f):
    return f"{api(site)}/Meetings/GetMeetingFileStream(fileId={int(f['fileId'])},plainText=false)"

def collect(a):
    site = a["site"]
    flt = f"startDateTime ge {a['since']}T00:00:00Z"
    if a.get("category"):
        flt += f" and categoryName eq '{a['category'].replace(chr(39), chr(39) * 2)}'"
    events, skip = [], 0
    while len(events) < MAX_EVENTS:
        q = urllib.parse.urlencode({"$filter": flt, "$orderby": "startDateTime desc", "$top": 100, "$skip": skip}, safe="$'(),:")
        rows = fetch(f"{api(site)}/Events?{q}").get("value")
        if not rows:
            break
        events += rows
        skip += len(rows)
    files = {}
    n = int(a["max_files"])
    for e in events:
        for f in e.get("publishedFiles") or []:
            if len(files) >= n:
                break
            data = fetch(file_url(site, f), raw=True)
            if len(data) <= MAX_BYTES:
                files[str(f["fileId"])] = base64.b64encode(data).decode()
    return {"site": site, "since": a["since"], "events": events, "files": files}

def cell(v):
    return str(v if v is not None else "").replace("|", "/").replace("\n", " ")[:120]

def safe(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")[:60] or "file"

def build(c, a, collected):
    site = c["site"]
    portal = f"https://{site}.portal.civicclerk.com/"
    notes, rows, links, originals = [], [], [], []
    events = sorted(c["events"], key=lambda e: e.get("startDateTime") or "")
    for e in events:
        date = (e.get("startDateTime") or "")[:10]
        fl = e.get("publishedFiles") or []
        loc = e.get("eventLocation") or {}
        rows.append(f"| {date} | {cell(e.get('eventName'))} | {cell(e.get('categoryName') or e.get('eventCategoryName'))} | {', '.join(sorted({f.get('type', '') for f in fl})) or 'none'} |")
        body = [f"- Category: {e.get('categoryName') or e.get('eventCategoryName') or ''}", f"- Location: {loc.get('address1') or ''}"]
        for f in fl:
            u = file_url(site, f)
            body.append(f"- {f.get('type')}: {f.get('name')} (file {f.get('fileId')}) {u}")
            links.append(f"| {date} | {cell(f.get('type'))} | {cell(f.get('name'))} | {f.get('fileId')} | {u} |")
        notes.append({"kind": "event", "meeting_date": date, "meeting_type": e.get("categoryName") or e.get("eventCategoryName") or "", "title": e.get("eventName") or e.get("agendaName") or "Meeting",
                      "record_ref": f"civicclerk:{site}:{e['id']}", "source_url": portal, "body_md": "\n".join(body)})
    for fid, b64 in sorted(c.get("files", {}).items(), key=lambda kv: int(kv[0])):
        meta = next((f for e in events for f in e.get("publishedFiles") or [] if str(f["fileId"]) == fid), {})
        originals.append({"filename": f"{fid}-{safe(meta.get('type', 'file'))}.pdf", "content_b64": b64})
    originals.insert(0, {"filename": "events.json", "text": json.dumps({"site": site, "since": c["since"], "events": events}, indent=1, sort_keys=True)})
    title = f"CivicClerk {site} meetings since {c['since']}"
    md = (f"# {title}\n\nSource: {portal} (public portal, API {api(site)}). Collected {collected}. {len(events)} meeting(s), {len(links)} published file(s), {len(originals) - 1} downloaded.\n\n"
          "| Date | Meeting | Category | Files |\n|---|---|---|---|\n" + "\n".join(rows) + "\n\n## Published files\n\n"
          "| Date | Type | Name | File id | Download |\n|---|---|---|---|---|\n" + "\n".join(links) + "\n")
    return {"evidence": {"title": title, "type": "document", "tier": "T1", "source_location": portal, "collected": collected, "content_md": md, "originals": originals},
            "facts": [], "board_notes": notes}

def main():
    a = json.load(sys.stdin)
    if not re.fullmatch(r"[A-Za-z0-9-]+", a.get("site") or ""):
        raise SystemExit("site must be the portal's site name, such as lakewoodco")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.get("since") or ""):
        raise SystemExit("since must be YYYY-MM-DD")
    a["max_files"] = max(0, min(int(10 if a.get("max_files") in (None, "") else a["max_files"]), 50))
    c = json.load(open(a["fixture"])) if a.get("fixture") else collect(a)
    c["site"], c["since"] = a["site"], a["since"]
    print(json.dumps(build(c, a, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
