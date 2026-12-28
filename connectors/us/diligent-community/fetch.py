#!/usr/bin/env python3
"""Diligent Community connector (v0.1). stdin: {"base_url", "from", "to", "pay"?, "fixture"?}; stdout: connector JSON.
Collects the public meeting list and each meeting's document list, and emits one board note per meeting that says
what is posted (agenda, minutes, packet). Standard library only; requests are spaced 1 s apart.
Live endpoints used (public, unauthenticated): /Services/MeetingsService.svc/meetings?from=&to= and
/Services/MeetingsService.svc/meetings/<id>/meetingDocuments. The document-list field names are read
defensively. Verified against a live portal on 2026-12-09: the list is {"Documents": [{Name/Title, DocumentType (int; 1 = agenda),
Format, Html, AgendaCover, ...}]}. The numeric type for minutes has not been seen yet, so minutes are detected by "minute" in the
document name or type label. The raw response (including inline agenda HTML) is kept as the evidence original."""
import base64, datetime as dt, hashlib, html, json, re, sys, time, urllib.parse, urllib.request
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

MAX_FILE = 60 * 1024 * 1024
FILE_HOSTS = ("docs.google.com", "drive.google.com")

def fetch_bytes(url):
    time.sleep(1.0)
    req = urllib.request.Request(url, headers={"User-Agent": "public-records-toolkit connector us-diligent-community"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read(MAX_FILE + 1)

def file_links(base, agenda_html):
    """Files an inline agenda links to: a Google Sheet (as CSV), a Google Drive or Doc file, or a document on the portal itself."""
    host = urllib.parse.urlparse(base).netloc
    out, seen = [], set()
    for href, label in re.findall(r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', agenda_html or "", re.S | re.I):
        u = html.unescape(href).strip()
        p = urllib.parse.urlparse(u)
        if p.scheme != "https":
            continue
        m = re.match(r"/spreadsheets/d/([\w-]{20,})", p.path)
        if p.netloc == "docs.google.com" and m:
            gid = re.search(r"gid=(\d+)", u)
            u = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" + (f"&gid={gid.group(1)}" if gid else "")
        elif p.netloc == "docs.google.com" and re.match(r"/document/d/([\w-]{20,})", p.path):
            u = f"https://docs.google.com/document/d/{re.match(r'/document/d/([\w-]{20,})', p.path).group(1)}/export?format=docx"
        elif p.netloc == "drive.google.com" and re.search(r"/file/d/([\w-]{20,})", p.path):
            u = f"https://drive.google.com/uc?export=download&id={re.search(r'/file/d/([\w-]{20,})', p.path).group(1)}"
        elif not (p.netloc == host and re.search(r"\.(pdf|docx?|xlsx?|pptx?|csv)$", p.path, re.I)):
            continue
        if u in seen:
            continue
        seen.add(u)
        out.append({"id": hashlib.sha256(u.encode()).hexdigest()[:12], "url": u, "title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", label))).strip()})
    return out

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
    only = {x.strip() for x in str(args.get("meetings") or "").split(",") if x.strip()}
    known = args.get("known") or {}
    if isinstance(known, str):
        known = json.loads(known or "{}")
    want_files = str(args.get("attachments") or "no").lower() in ("yes", "true", "1")
    max_files = max(1, min(int(args.get("max_files") or 60), 200))
    meetings = [m for m in get(base, "meetings", **{"from": args["from"], "to": args["to"]}) if not only or str(m["Id"]) in only]
    docs, files, prints, skipped = {}, {}, {}, []
    for m in meetings:
        k = str(m["Id"])
        try:
            docs[k] = get(base, f"meetings/{m['Id']}/meetingDocuments")
        except Exception as e:
            docs[k] = {"error": str(e)}
        agenda = "\n".join(str(d.get("Html") or "") for d in (docs[k].get("Documents") or [] if isinstance(docs[k], dict) else docs[k] if isinstance(docs[k], list) else []) if isinstance(d, dict))
        links = file_links(base, agenda)
        prints[k] = hashlib.sha256((json.dumps(docs[k], sort_keys=True) + "|" + ",".join(sorted(l["url"] for l in links))).encode()).hexdigest()[:20]
        if known.get(k) == prints[k]:
            skipped.append(k)
            continue
        if want_files:
            got = []
            for l in links[:max_files]:
                try:
                    data = fetch_bytes(l["url"])
                except Exception as e:
                    got.append(dict(l, error=str(e)[:200])); continue
                got.append(dict(l, error="file over 60 MB, not saved") if len(data) > MAX_FILE else dict(l, b64=base64.b64encode(data).decode()))
            files[k] = {"files": got, "not_fetched": max(0, len(links) - max_files)}
    return {"base_url": base, "from": args["from"], "to": args["to"], "meetings": meetings, "documents": docs, "files": files, "fingerprints": prints, "skipped": skipped, "pay": str(args.get("pay") or "known").lower()}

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

def safe(name):
    return (re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file")[:90]

EXT = {"csv": ".csv", "docx": ".docx", "download": ""}

def build(c, collected):
    pay = []
    notes, table, originals, texts, listed = [], ["| Date | Meeting | Published | Documents | Minutes posted | Attachments saved |", "|---|---|---|---|---|---|"], [], [], []
    skipped = set(c.get("skipped") or [])
    for m in sorted(c["meetings"], key=lambda x: x.get("MeetingDate", "")):
        k = str(m["Id"])
        if k in skipped:
            continue
        raw = c["documents"].get(k, [])
        rows = doc_rows(raw)
        minutes = [r for r in rows if "minute" in (r["name"] + " " + r["type"]).lower()]
        agenda = "\n".join(str(d.get("Html") or "") for d in (raw.get("Documents") or [] if isinstance(raw, dict) else raw if isinstance(raw, list) else []) if isinstance(d, dict))
        day = str(m.get("MeetingDate", ""))[:10]
        if agenda.strip():
            originals.append({"filename": f"agenda-{day}-{k}.html", "text": agenda})
            texts.append({"filename": f"agenda-{day}-{k}.txt", "text": doctext.html_text(agenda)})
        readable = [(f"agenda-{day}-{k}.html", "html", agenda, c["base_url"])] if agenda.strip() else []
        att = (c.get("files") or {}).get(k) or {}
        saved, failed = 0, []
        for f in att.get("files", []):
            if "b64" not in f:
                failed.append(f"{f['title'] or f['id']}: {f.get('error', 'not fetched')}"); continue
            data = base64.b64decode(f["b64"])
            ext = ".csv" if "format=csv" in f["url"] else ".docx" if "format=docx" in f["url"] else ""
            name = f"{day.replace('-', '')}-{f['id']}-{safe(f['title'] or f['url'].rsplit('/', 1)[-1])}"
            name = name if not ext or name.lower().endswith(ext) else name + ext
            originals.append({"filename": name, "content_b64": f["b64"]})
            t, mode = doctext.text(data, name)
            if t.strip():
                texts.append({"filename": name + ".txt", "text": t})
                readable.append((name, "csv", data.decode("utf-8", "replace"), f["url"]) if ext == ".csv" else (name, "text", t, f["url"]))
            listed.append({"meeting": k, "date": day, "file": name, "title": f["title"], "url": f["url"], "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "text": mode})
            saved += 1
        found = payrows.collect(readable, day) if payrows and c.get("pay") in ("known", "all") else []
        pay += found
        lines = [f"- Location: {m.get('MeetingLocation') or 'n/a'}; time: {m.get('MeetingTime') or 'n/a'}",
                 f"- Published on the portal: {'yes' if m.get('Published') else 'no'}",
                 f"- Documents posted: {len(rows)}" + ("" if not rows else " (" + "; ".join(f"{r['name']} [{r['type']}]" for r in rows) + ")"),
                 f"- **Minutes posted: {'yes' if minutes else 'no'}**"]
        if att:
            lines.append(f"- Attachments saved: {saved}" + (f"; not saved: {len(failed)}" if failed else "") + (f"; over the per-run limit: {att['not_fetched']}" if att.get("not_fetched") else ""))
        notes.append({"kind": "event", "meeting_date": m["MeetingDate"], "meeting_type": m.get("MeetingTypeName", ""),
                      "title": m.get("CleanName") or m.get("Name", ""), "body_md": "\n".join(lines) + f"\n\n_Checked {collected}._",
                      "record_ref": f"diligent:{m['Id']}"})
        table.append(f"| {m['MeetingDate']} | {notes[-1]['title']} | {'yes' if m.get('Published') else 'no'} | {len(rows)} | {'yes' if minutes else 'no'} | {saved if att else ''} |")
    if not notes:
        return {"unchanged": "no meeting's documents or links have changed"}
    md = f"# Meeting schedule {c['from']} to {c['to']}\n\nSource: {c['base_url']} (public meeting feed). Collected {collected}.\n\n" + "\n".join(table) + "\n"
    if listed:
        md += "\n## Attachments\n\n| Date | File | Title | Text | SHA-256 |\n|---|---|---|---|---|\n" + "\n".join(f"| {x['date']} | {x['file']} | {x['title']} | {x['text']} | {x['sha256'][:16]}… |" for x in listed) + "\n"
    if pay:
        texts.append({"filename": "pay-lines.csv", "text": payrows.sheet(pay)})
        md += f"\n{len(pay)} pay line(s) read from the personnel lists (all in pay-lines.csv). These are amounts the board's lists print, not proof of payment.\n"
    keep = {k: v for k, v in c.items() if k not in ("files", "pay")}
    originals.insert(0, {"filename": "meetings.json", "text": json.dumps({**keep, "files": listed, "filed": [str(m["Id"]) for m in c["meetings"] if str(m["Id"]) not in skipped]}, indent=1, sort_keys=True)})
    title = f"Diligent Community meeting schedule {c['from']} to {c['to']}" if c["from"] != c["to"] else f"Diligent Community meeting {c['from']}: " + ", ".join(n["title"] for n in notes)[:120]
    ev = {"title": title, "type": "document", "tier": "T1", "source_location": c["base_url"], "collected": collected, "content_md": md, "originals": originals}
    if texts:
        ev["text"] = texts
    return {"evidence": ev, "facts": payrows.facts(pay, "diligent", c["pay"]) if pay else [], "board_notes": notes}

def fake_http(pages):
    """Offline: answer requests from a fixture's {url: JSON value, text, or {"b64": ...}} map (tests run the real collect path)."""
    global get, fetch_bytes
    def get(base, path, **params):
        url = f"{base.rstrip('/')}/Services/MeetingsService.svc/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        if url not in pages:
            raise OSError(f"HTTP Error 404: {url}")
        return pages[url]
    def fetch_bytes(url):
        v = pages.get(url)
        if v is None:
            raise OSError(f"HTTP Error 404: {url}")
        return base64.b64decode(v["b64"]) if isinstance(v, dict) and "b64" in v else (v if isinstance(v, str) else json.dumps(v)).encode()

def main():
    args = json.load(sys.stdin)
    fx = json.load(open(args["fixture"])) if args.get("fixture") else None
    if fx and "http" in fx:
        fake_http(fx["http"]); fx = None
    c = fx if fx else collect(args)
    print(json.dumps(build(c, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
