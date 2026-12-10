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
    how = ""
    if summary:
        how = f"{summary.get('pages', 0)} page(s): {summary.get('text_pages', 0)} read from the text layer, {summary.get('ocr_pages', 0)} by OCR, {summary.get('unread_pages', 0)} unread; {summary.get('characters', 0):,} characters."
    md0 = [f"{len(facts)} pay record(s) read from the text were added to the people named (the document date, {facts[0]['date'] or 'not found'}, is used for all of them)."] if facts else []
    md = [f"# {src.name}", "", f"Dropped into the case dropbox and registered {today}. Provided by: {a.get('provided_by') or 'not stated'}.",
          f"SHA-256 of the original: {sha256(src)}.", ""]
    if how:
        md += ["**Text extraction:** " + how, ""]
    if md0:
        md += ["**Pay records:** " + md0[0], ""]
    sf = [f for f in facts if f["field"] == "sos_filing"]
    if sf:
        md += [f"**Secretary of State filings:** {len(sf)} dated filing(s) were added to the business with entity number {sf[0]['match']['value']}.", ""]
    for w in summary.get("warnings") or []:
        md.append(f"- Warning: {w}")
    md += ["", "OCR text can contain errors. Check the original before quoting it."]
    print(json.dumps({"evidence": {"title": src.stem[:120], "type": "document", "tier": "T3", "source_location": a.get("source_url") or f"dropbox: {src.name}", "collected": today,
                                   "content_md": "\n".join(md) + "\n", "originals": [{"filename": src.name, "copy_from": str(src)}], "text": texts}, "facts": facts}))

if __name__ == "__main__":
    main()
