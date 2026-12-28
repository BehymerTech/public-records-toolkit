#!/usr/bin/env python3
"""BoardDocs connector. stdin: {"site", "committee", "from", "to", "limit"?, "meetings"?, "attachments"?, "max_files"?, "known"?, "pay"?, "fixture"?}; stdout: connector JSON.
Lists the public meetings for a committee in a date range and saves each meeting's detailed agenda (raw HTML plus plain text).
With attachments=yes it also downloads every file the printed agenda links to (/files/<id>/$file/<name>) and saves its text
(datastore/doctext.py). meetings= limits the run to those meeting ids; known= {meeting id: fingerprint} skips a meeting whose agenda and
file list have not changed (the board watch passes it). BoardDocs' one-page printed agenda sometimes comes back empty (seen Dec. 2026): the agenda is
then put together from its items' own pages. pay=known|all|no reads the pay lines of the personnel lists (datastore/payrows.py). Emits one board note per meeting. It does not parse votes. Requests spaced 1 s apart."""
import base64, datetime as dt, hashlib, html, http.cookiejar, json, re, sys, time, urllib.parse, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
try:
    from datastore import doctext, payrows               # the toolkit's text reader (PDF, Word, Excel, PowerPoint, CSV, HTML) and its reader of pay lines
except ImportError:                                      # a copy of this connector outside the toolkit: files are saved without their text
    payrows = None
    class doctext:
        @staticmethod
        def html_text(h):
            return re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?i)</(p|div|li|tr|h\d)>|<br\s*/?>", "\n", h or "")))).strip()
        @staticmethod
        def text(data, name=""):
            return "", "no text reader"

LINK_RX = re.compile(r'<a\b[^>]*?href="([^"]*?/p?files/([A-Z0-9]{12})/\$file/[^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
MAX_FILE = 60 * 1024 * 1024

UA = "Mozilla/5.0 public-records-toolkit connector us-boarddocs"

def opener():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

def request(op, url, data=None, raw=False):
    time.sleep(1.0)
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    with op.open(req, timeout=180) as r:
        b = r.read(MAX_FILE + 1) if raw else r.read()
        return b if raw else b.decode("utf-8", "replace")

def file_links(site, h):
    """The files a printed agenda links to: [{id, url, title}], once each, in order."""
    host = re.match(r"https?://[^/]+", site).group(0)
    out, seen = [], set()
    for href, fid, label in LINK_RX.findall(h):
        href = html.unescape(href)
        if href.startswith("/"):
            href = host + href
        if not href.startswith(host + "/") or fid in seen:
            continue
        seen.add(fid)
        out.append({"id": fid, "url": href.replace("/pfiles/", "/files/"), "title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", label))).strip()})
    return out

def fingerprint(agenda_html, links):
    words = " ".join(re.findall(r"\w+", to_text(agenda_html).lower()))
    return hashlib.sha256((words + "|" + ",".join(sorted(l["id"] for l in links))).encode()).hexdigest()[:20]

def to_text(h):
    h = re.sub(r"(?s)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"</(tr|p|div|li|h\d)>", "\n", h, flags=re.I)
    return re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))

def collect(a):
    site = a["site"].rstrip("/")
    if not site.startswith("https://"):
        raise SystemExit("site must be https")
    lo, hi = a["from"].replace("-", ""), a["to"].replace("-", "")
    only = {x.strip() for x in str(a.get("meetings") or "").split(",") if x.strip()}
    known = a.get("known") or {}
    if isinstance(known, str):
        known = json.loads(known or "{}")
    op = opener()
    request(op, site + "/Public?open")
    meetings = json.loads(request(op, site + "/BD-GetMeetingsList?open", {"current_committee_id": a["committee"]}))
    meetings = [m for m in meetings if m.get("numberdate") and m.get("unique") and lo <= m["numberdate"] <= hi and (not only or m["unique"] in only)]
    meetings.sort(key=lambda m: m["numberdate"])
    limit = int(a.get("limit") or 10)
    want_files = str(a.get("attachments") or "no").lower() in ("yes", "true", "1")
    max_files = max(1, min(int(a.get("max_files") or 60), 200))
    agendas, files, prints, skipped = {}, {}, {}, []
    over = 0
    for m in meetings:
        if len(agendas) >= limit:
            over += 1
            continue
        h = request(op, f"{site}/PRINT-AgendaDetailed?open&id={m['unique']}")
        if len(to_text(h).strip()) < 40:
            h = by_items(op, site, a["committee"], m["unique"])
        if len(to_text(h).strip()) < 40:
            raise SystemExit(f"BoardDocs returned an empty agenda for the {iso(m['numberdate'])} meeting ({m['unique']}): nothing was filed")
        links = file_links(site, h)
        prints[m["unique"]] = fingerprint(h, links)
        if known.get(m["unique"]) == prints[m["unique"]]:
            skipped.append(m["unique"])
            continue
        agendas[m["unique"]] = h
        if want_files:
            got = []
            for l in links[:max_files]:
                try:
                    data = request(op, l["url"], raw=True)
                except Exception as e:
                    got.append(dict(l, error=str(e)[:200])); continue
                got.append(dict(l, error="file over 60 MB, not saved") if len(data) > MAX_FILE else dict(l, b64=base64.b64encode(data).decode()))
            files[m["unique"]] = {"files": got, "not_fetched": max(0, len(links) - max_files)}
    return {"site": site, "committee": a["committee"], "from": a["from"], "to": a["to"], "meetings": meetings, "agendas": agendas, "files": files,
            "fingerprints": prints, "skipped": skipped, "truncated": over, "pay": str(a.get("pay") or "known").lower()}

def by_items(op, site, committee, meeting):
    """The detailed agenda built from each item's own page and file list, for when the printed one is empty."""
    listing = request(op, site + "/BD-GetAgenda?open", {"id": meeting, "current_committee_id": committee})
    out = []
    for tag, uid, rest in re.findall(r'<(dt|li)\b[^>]*?\bunique="([A-Z0-9]{12})"[^>]*>(.*?)</\1>', listing, re.S):
        head = re.sub(r"\s+", " ", " ".join(re.findall(r'<span class="(?:order|category-name|title)">(.*?)</span>', rest, re.S))).strip()
        if tag == "dt":
            out.append(f"<h2>{head}</h2>"); continue
        page = request(op, site + "/BD-GetAgendaItem?open", {"id": uid, "current_committee_id": committee})
        page = re.sub(r'(?s)<div class="content-navigation">.*?(?=<div[^>]*class="[^"]*(?:itembody|container|agenda-item)|<dl|<table|$)', "", page, count=1)
        files = request(op, site + "/BD-GetPublicFiles?open", {"id": uid, "current_committee_id": committee}) if "Contains an Attachment" in rest else ""
        out.append(f"<h3>{head}</h3>\n<div>{page}</div>\n<div>{files}</div>")
    return "\n".join(out)

def iso(numberdate):
    return f"{numberdate[:4]}-{numberdate[4:6]}-{numberdate[6:]}"

def safe(name):
    return (re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file")[:90]

def build(c, collected):
    notes, originals, texts, rows, listed, pay = [], [], [], [], [], []
    for m in c["meetings"]:
        day = iso(m["numberdate"])
        got = m["unique"] in c["agendas"]
        if not got and (m["unique"] in (c.get("skipped") or []) or "fingerprints" in c):
            continue                                                   # unchanged since the last run, or over this run's limit (counted in the summary)
        text = to_text(c["agendas"][m["unique"]]) if got else ""
        if got:
            originals.append({"filename": f"agenda-{m['numberdate']}-{m['unique']}.html", "text": c["agendas"][m["unique"]]})
            texts.append({"filename": f"agenda-{m['numberdate']}-{m['unique']}.txt", "text": text})
        page_url = f"{c['site']}/PRINT-AgendaDetailed?open&id={m['unique']}"
        readable = [(f"agenda-{m['numberdate']}-{m['unique']}.html", "html", c["agendas"][m["unique"]], page_url)] if got else []
        att = (c.get("files") or {}).get(m["unique"]) or {}
        saved, failed = 0, []
        for f in att.get("files", []):
            if "b64" not in f:
                failed.append(f"{f['title'] or f['id']}: {f.get('error', 'not fetched')}"); continue
            data = base64.b64decode(f["b64"])
            name = f"{m['numberdate']}-{f['id']}-{safe(urllib.parse.unquote(f['url'].rsplit('/', 1)[-1]))}"
            originals.append({"filename": name, "content_b64": f["b64"]})
            t, mode = doctext.text(data, name)
            if t.strip():
                texts.append({"filename": name + ".txt", "text": t})
                readable.append((name, "csv" if name.lower().endswith(".csv") else "text", t, f["url"]))
            listed.append({"meeting": m["unique"], "date": day, "file": name, "title": f["title"], "url": f["url"], "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "text": mode})
            saved += 1
        found = payrows.collect(readable, day) if payrows and c.get("pay") in ("known", "all") else []
        pay += found
        body = [f"- Meeting: {m.get('name', '')}", f"- Agenda text saved: {'yes (' + str(len(text)) + ' characters)' if got else 'no (over the per-run limit)'}"]
        if att:
            body.append(f"- Attachments saved: {saved}" + (f"; not saved: {len(failed)}" if failed else "") + (f"; over the per-run limit: {att['not_fetched']}" if att.get("not_fetched") else ""))
        notes.append({"kind": "event", "meeting_date": day, "meeting_type": m.get("name", ""), "title": m.get("name", "") or day,
                      "body_md": "\n".join(body) + f"\n\n_Checked {collected}._", "record_ref": f"boarddocs:{m['unique']}",
                      "source_url": f"{c['site']}/PRINT-AgendaDetailed?open&id={m['unique']}"})
        rows.append(f"| {day} | {m.get('name', '')} | {'yes' if got else 'no'} | {saved if att else ''} |")
    if not notes:
        return {"unchanged": "no meeting's agenda or file list has changed"}
    originals.insert(0, {"filename": "meetings.json", "text": json.dumps({**{k: c[k] for k in ("site", "committee", "from", "to", "meetings")}, "fingerprints": c.get("fingerprints", {}),
                                                                      "filed": sorted(c["agendas"]), "files": listed}, indent=1, sort_keys=True)})
    md = (f"# BoardDocs meetings {c['from']} to {c['to']}\n\nSource: {c['site']} (public). Collected {collected}.\n\n"
          "| Date | Meeting | Agenda text saved | Attachments saved |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")
    if listed:
        md += "\n## Attachments\n\n| Date | File | Title | Text | SHA-256 |\n|---|---|---|---|---|\n" + "\n".join(f"| {x['date']} | {x['file']} | {x['title']} | {x['text']} | {x['sha256'][:16]}… |" for x in listed) + "\n"
    if pay:
        texts.append({"filename": "pay-lines.csv", "text": payrows.sheet(pay)})
        md += f"\n{len(pay)} pay line(s) read from the personnel lists (all in pay-lines.csv). These are amounts the board's lists print, not proof of payment.\n"
    if c.get("truncated"):
        md += f"\n{c['truncated']} more meeting(s) in range were not fetched (per-run limit). Re-run with a narrower range.\n"
    title = f"BoardDocs agendas {c['from']} to {c['to']}" if c["from"] != c["to"] else f"BoardDocs meeting {c['from']}: " + ", ".join(n["title"] for n in notes)[:120]
    return {"evidence": {"title": title, "type": "document", "tier": "T1", "source_location": c["site"],
                         "collected": collected, "content_md": md, "originals": originals, "text": texts},
            "facts": payrows.facts(pay, "boarddocs", c["pay"]) if pay else [], "board_notes": notes}

def fake_http(pages):
    """Offline: answer requests from a fixture's {url or "POST url": text, or {"b64": ...}} map (tests run the real collect path)."""
    global request, opener
    def request(op, url, data=None, raw=False):
        v = pages.get(("POST " if data is not None else "") + url)
        if v is None:
            raise OSError(f"HTTP Error 404: {url}")
        b = base64.b64decode(v["b64"]) if isinstance(v, dict) else v.encode()
        return b if raw else b.decode("utf-8", "replace")
    opener = lambda: None

def main():
    a = json.load(sys.stdin)
    fx = json.load(open(a["fixture"])) if a.get("fixture") else None
    if fx and "http" in fx:
        fake_http(fx["http"]); fx = None
    c = fx if fx else collect(a)
    print(json.dumps(build(c, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
