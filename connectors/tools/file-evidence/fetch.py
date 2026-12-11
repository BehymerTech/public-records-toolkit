#!/usr/bin/env python3
"""Register a dropped file as an evidence item. stdin: {"file", "work_dir"?, "provided_by"?}; stdout: connector JSON.
The original is copied by the runner (copy_from), so a large PDF never passes through this process. The extracted text and a one-line
summary of how it was read (text layer, OCR, unread pages) come from the previous pipeline step, if there was one."""
import datetime as dt, hashlib, json, sys
from pathlib import Path

def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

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
    facts = []
    if work and (work / "pay_events.json").exists():                           # from the optional pay-history step
        pay = json.loads((work / "pay_events.json").read_text())
        sha = sha256(src)
        for i, r in enumerate(pay.get("rows") or []):
            facts.append({"entity_type": "Person", "name": r["name"], "field": "pay_event", "value": r["amounts"],
                          "note": f"{r['detail']} [dropbox: {src.name}, page {r.get('page', 1)}]"[:1500], "date": pay.get("date") or None, "record_ref": f"{sha[:12]}:{r.get('page', 1)}:{i}"})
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
    how = ""
    if summary:
        how = f"{summary.get('pages', 0)} page(s): {summary.get('text_pages', 0)} read from the text layer, {summary.get('ocr_pages', 0)} by OCR, {summary.get('unread_pages', 0)} unread; {summary.get('characters', 0):,} characters."
    pay_facts = [f for f in facts if f["field"] == "pay_event"]
    md0 = [f"{len(pay_facts)} pay record(s) read from the text were added to the people named (the document date, {pay_facts[0]['date'] or 'not found'}, is used for all of them)."] if pay_facts else []
    md = [f"# {src.name}", "", f"Dropped into the case dropbox and registered {today}. Provided by: {a.get('provided_by') or 'not stated'}.",
          f"SHA-256 of the original: {sha256(src)}.", ""]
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
    for w in summary.get("warnings") or []:
        md.append(f"- Warning: {w}")
    md += ["", "OCR text can contain errors. Check the original before quoting it."]
    print(json.dumps({"evidence": {"title": src.stem[:120], "type": "document", "tier": "T3", "source_location": a.get("source_url") or f"dropbox: {src.name}", "collected": today,
                                   "content_md": "\n".join(md) + "\n", "originals": [{"filename": src.name, "copy_from": str(src)}], "text": texts}, "facts": facts}))

if __name__ == "__main__":
    main()
