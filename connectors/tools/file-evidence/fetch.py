#!/usr/bin/env python3
"""Register a dropped file as an evidence item. stdin: {"file", "work_dir"?, "provided_by"?}; stdout: connector JSON.
The original is copied by the runner (copy_from), so a large PDF never passes through this process. The extracted text and a one-line
summary of how it was read (text layer, OCR, unread pages) come from the previous pipeline step, if there was one."""
import datetime as dt, hashlib, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from datastore import identity, mediainfo, newstitle

def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

MAX_MENTIONS = 40
SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}

def mention_keys(e):
    """The word sequences that count as this entity being named: the full name as written, and for a person the 'Last, First Middle' order forms use."""
    toks = [t for t in re.findall(r"[a-z0-9&']+", e["n"].lower().replace("\u2019", "'")) if t not in SUFFIXES]
    if len(toks) < 2:
        return []
    keys = [" ".join(toks)]
    if e["t"] == "Person":
        keys.append(" ".join([toks[-1]] + toks[:-1]))
    return keys

def find_mentions(texts, entities, area=(), skipped=None):
    """{entity id: (entity, filename, snippet, count)} for entities whose full name appears in the text. Exact word-for-word matching only; a name is never matched on
    first and last name alone when the record carries more, and the runner has already left out names that belong to two records."""
    index = {}
    for e in entities or []:
        for k in mention_keys(e):
            index.setdefault(k, e)
    found = {}
    for t in texts:
        low = t["text"].lower().replace("\u2019", "'")
        toks = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[a-z0-9&']+", low)]
        words = [x[0] for x in toks]
        for i in range(len(words)):
            for n in range(2, 7):
                if i + n > len(words):
                    break
                e = index.get(" ".join(words[i:i + n]))
                if not e:
                    continue
                a, b = toks[i][1], toks[i + n - 1][2]
                if e["t"] == "Person":                                  # a name is not identity: an address or middle name printed with it can show someone else
                    why = identity.conflict(t["text"], a, b, e["n"], e.get("z") or (), area, e.get("m") or ())
                    if why:
                        if skipped is not None and e["id"] not in found:
                            skipped.setdefault(e["id"], (e, why))
                        continue
                skipped is not None and skipped.pop(e["id"], None)
                if e["id"] in found:
                    found[e["id"]][3] += 1
                    continue
                found[e["id"]] = [e, t["filename"], identity.snippet(t["text"], a, b), 1]     # whole words, sentence edges when near, "…" where cut
    return found

OFFICE = {".docx", ".docm", ".dotx", ".dotm", ".xlsx", ".xlsm", ".xltx", ".xltm", ".pptx", ".pptm", ".potx", ".ppsx", ".odt", ".ott", ".ods", ".ots", ".odp", ".otp",
          ".doc", ".dot", ".rtf", ".wpd", ".wps", ".pages", ".sxw", ".xls", ".xlt", ".xlsb", ".wk1", ".wks", ".numbers", ".sxc", ".ppt", ".pot", ".pps", ".key", ".sxi"}   # as datastore/doctext.OFFICE
MEDIA = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".flac", ".aac", ".wma", ".amr", ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg", ".3gp"}   # as datastore/speech.MEDIA

def main():
    a = json.load(sys.stdin)
    src = Path(a["file"])
    if not src.is_file():
        raise SystemExit(f"no such file: {src}")
    today = dt.date.today().isoformat()
    work = Path(a["work_dir"]) if a.get("work_dir") else None
    texts, summary = [], {}
    if work and (work / "summary.json").exists():
        summary = json.loads((work / "summary.json").read_text())
    if work and (work / "text").is_dir():
        texts = [{"filename": p.name, "text": p.read_text(encoding="utf-8", errors="replace")} for p in sorted((work / "text").glob("*.txt"))]
    if a.get("source_url") and texts:                                          # a saved web page that is only a server's error or a bot check is not evidence
        from datastore.capture import error_page_reason
        err = error_page_reason("\n".join(t["text"] for t in texts))
        if err:
            raise SystemExit(f"not filed: the copy of {a['source_url']} is {err[6:]}. Capture the page again later or save it by hand from a browser that can open it")
    facts = []
    if work and (work / "pay_events.json").exists():                           # from the optional pay-history step
        pay = json.loads((work / "pay_events.json").read_text())
        sha = sha256(src)
        for i, r in enumerate(pay.get("rows") or []):
            facts.append({"entity_type": "Person", "name": r["name"], "field": "pay_event", "value": r["amounts"],
                          "note": f"{r['detail']} [dropbox: {src.name}, page {r.get('page', 1)}]"[:1500], "date": pay.get("date") or None, "record_ref": f"{sha[:12]}:{r.get('page', 1)}:{i}"})
    sos = {}
    if work and (work / "sos_filings.json").exists():                          # from the optional Secretary of State step
        sos = json.loads((work / "sos_filings.json").read_text())
        for r in sos.get("rows") or []:
            if sos.get("entity_no"):
                facts.append({"entity_type": "Business", "name": f"Ohio entity {sos['entity_no']}", "match": {"field": "entity_no", "value": sos["entity_no"]},
                              "field": "sos_filing", "value": r["description"], "date": r["date"], "record_ref": r["doc_id"],
                              "note": f"Ohio Secretary of State document {r['doc_id']} [dropbox: {src.name}, page {r.get('page', 1)}]"})
    profs = []
    if work and (work / "linkedin_profile.json").exists():                        # from the optional LinkedIn-profile step
        profs = json.loads((work / "linkedin_profile.json").read_text()).get("profiles") or []
        sha = sha256(src)
        mon = lambda ym: dt.date(int(ym[:4]), int(ym[5:7]), 1).strftime("%b %Y")
        for n, prof in enumerate(profs):
            where = f"LinkedIn profile {prof.get('profile') or ''} (self-reported, not independently verified) [dropbox: {src.name}]"
            for i, j in enumerate(prof.get("jobs") or []):
                span = f"{mon(j['start'])} \u2013 " + ("present" if j["current"] else mon(j["end"]))
                val = ", ".join(x for x in (j["title"], j.get("employer")) if x) + f" ({span})"
                facts.append({"entity_type": "Person", "name": prof["name"], "field": "employment", "value": val, "date": j["start"] + "-01",
                              "note": f"per {where}; line read: {j['raw']}"[:1500], "record_ref": f"{sha[:12]}:{n}:job:{i}"})
            for field, key in (("linkedin_headline", "headline"), ("linkedin_connections", "connections"), ("linkedin_followers", "followers")):
                if prof.get(key) not in (None, ""):
                    facts.append({"entity_type": "Person", "name": prof["name"], "field": field, "value": str(prof[key]),
                                  "note": f"per {where}; as captured {today}", "date": today, "record_ref": f"{sha[:12]}:{n}:profile"})
    mention_note, skipped = "", {}
    hits = find_mentions(texts, a.get("entities"), set(a.get("case_area") or ()), skipped) if a.get("entities") and not a.get("hold_names") else {}
    if a.get("hold_names"):
        mention_note = (f"not matched yet: {a['hold_names']}. Check the text, take out what is not the page's, then press \"Match names now\" on this item's page.")
    if hits and len(hits) <= MAX_MENTIONS:
        sha0 = sha256(src)
        for e, fn, snip, cnt in hits.values():
            facts.append({"entity_type": e["t"], "name": e["n"], "field": "mention", "value": snip,
                          "note": f"Named in {src.name} ({fn}), {cnt} time(s). Matched on the exact full name, which belongs to one record in the case; not yet confirmed to be the same person or organization. [dropbox: {src.name}]"[:1500],
                          "date": today, "record_ref": f"{sha0[:12]}:mention"})
        mention_note = f"{len(hits)} name(s) already in the case appear in the text and were noted on those records as mentions (exact full-name match; the AI pass checks they are the right people)."
    elif hits:
        mention_note = f"{len(hits)} names already in the case appear in the text: too many to note one by one (a roster or agenda), so none were attached automatically."
    how, mail_title = "", ""
    is_mail = Path(src).suffix.lower() in (".eml", ".msg")
    if is_mail:                                                       # the title says whose message it is and when, not the file name
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from datastore import mail
        try:
            mh = mail.parse(src.read_bytes(), src.name)
            hd = mh["headers"]
            mail_title = "Email: " + (hd.get("subject") or "(no subject)") + (f" ({', '.join(x for x in (hd.get('from', ''), hd.get('date', '')[:10]) if x)})" if hd.get("from") or hd.get("date") else "")
            how = (f"Email read as text: its headers, the list of attachments and the message text; {summary.get('characters', 0):,} characters. "
                   + (f"It has {len(mh['attachments'])} attachment(s): each one the dropbox reads is filed as its own evidence item naming this one in its chain of custody (the others are listed in the log)." if mh["attachments"] else "It has no attachments the dropbox keeps.")
                   + (f" The message text was read from its {mh['body_kind'].upper()} version." if mh["body_kind"] in ("html", "rtf") else ""))
        except Exception as e:                                        # an unreadable email is still filed as the original file
            how = f"The email could not be read ({e}); the original file is kept."
    if summary and not is_mail:
        how = (f"Recording transcribed on this machine (speech to text); {summary.get('characters', 0):,} characters. A machine transcript: check the recording before quoting it."
               if summary.get("transcribed") else
               f"Office file read as text: {summary.get('pages', 0)} part(s) (a spreadsheet's sheets or a presentation's slides are one part each); {summary.get('characters', 0):,} characters."
               + (" Converted by LibreOffice first (an older format); the original file is kept unchanged." if any("LibreOffice" in w for w in summary.get("warnings") or []) else "")
               if Path(src).suffix.lower() in OFFICE else
               f"{summary.get('pages', 0)} page(s): {summary.get('text_pages', 0)} read from the text layer, {summary.get('ocr_pages', 0)} by OCR, {summary.get('unread_pages', 0)} unread; {summary.get('characters', 0):,} characters.")
    pay_facts = [f for f in facts if f["field"] == "pay_event"]
    md0 = [f"{len(pay_facts)} pay record(s) read from the text were added to the people named (the document date, {pay_facts[0]['date'] or 'not found'}, is used for all of them)."] if pay_facts else []
    sos_title = str(sos.get("title") or "")                           # a Secretary of State filing is titled from what it says, not the name it was saved under
    news_title, news_url = "", ""
    if not is_mail:                                                   # a news article is titled outlet, date and headline (datastore/newstitle.py)
        body = "\n".join(t["text"] for t in texts)[:40000]
        meta = str(a.get("source_title") or "").strip()
        if not meta and src.suffix.lower() == ".pdf":
            meta = newstitle.pdf_title(src)
        elif not meta and src.suffix.lower() in (".html", ".htm"):
            m = re.search(r"<title[^>]*>(.*?)</title>", src.read_text(encoding="utf-8", errors="replace")[:200000], re.S | re.I)
            meta = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
        sites = a.get("news_sites") or None                           # the case's news sites (built-in list plus config/news-sites.yaml)
        news_title = newstitle.title(a.get("source_url") or "", meta, body, sites)
        news_url = newstitle.article_url(a.get("source_url") or "", body, sites) if news_title else ""
    rec = mediainfo.describe(src) if src.suffix.lower() in MEDIA else None     # a recording is titled with what it is, when it was made and its length
    rec_title = rec["title"] if rec else ""
    heading = (news_title or str(a.get("source_title") or "").strip() or mail_title or sos_title or rec_title or src.name)[:200]
    md = [f"# {heading}", "" if heading == src.name else f"File: {src.name}", "", f"Dropped into the case dropbox and registered {today}. Provided by: {a.get('provided_by') or 'not stated'}.",
          f"SHA-256 of the original: {sha256(src)}.", ""] + ([f"News article: {news_url}", ""] if news_url else [])
    if rec:
        md += rec["lines"] + [""]
    if how:
        md += ["**Text extraction:** " + how, ""]
    if md0:
        md += ["**Pay records:** " + md0[0], ""]
    sf = [f for f in facts if f["field"] == "sos_filing"]
    if sf:
        md += [f"**Secretary of State filings:** {len(sf)} dated filing(s) were added to the business with entity number {sf[0]['match']['value']}.", ""]
    for prof in profs:
        md += [f"**LinkedIn profile:** {len(prof.get('jobs') or [])} job(s) read for {prof['name']} and added as employment facts (T3, self-reported). Attached to the person with that name; a close but not exact name match is flagged for a person to confirm.", ""]
        md += [f"- Profile warning: {w}" for w in prof.get("warnings") or []]
    if mention_note:
        md += ["**Names in the case:** " + mention_note, ""]
    if skipped:
        md += ["**Same name, probably someone else (not noted as mentions):** " + "; ".join(f"{e['n']}: {why}" for e, why in skipped.values()) + ".", ""]
    for w in summary.get("warnings") or []:
        md.append(f"- Warning: {w}")
    if (summary.get("ocr_pages") or not summary) and not is_mail:
        md += ["", "OCR text can contain errors. Check the original before quoting it."]
    print(json.dumps({"evidence": {"title": (news_title or str(a.get("source_title") or "").strip() or mail_title or sos_title or rec_title or src.stem)[:200], "type": "recording" if Path(src).suffix.lower() in MEDIA else "email" if is_mail else "document", "tier": "T3", "source_location": a.get("source_url") or f"dropbox: {src.name}", "collected": today,
                                   "content_md": "\n".join(md) + "\n", "originals": [{"filename": src.name, "copy_from": str(src)}], "text": texts}, "facts": facts}))

if __name__ == "__main__":
    main()
