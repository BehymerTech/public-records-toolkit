#!/usr/bin/env python3
"""Ohio Secretary of State filing finder (pipeline step after OCR). stdin: {"file", "work_dir"}; stdout: a short JSON summary.
Reads work_dir/text/*.txt and writes work_dir/sos_filings.json: {"entity_no", "rows": [{date, doc_id, description, page}]}.
A row is a line shaped like the state's receipts and filing-history tables:  10/10/2017 201724302202 DOMESTIC NONPROFIT CORP - ARTICLES 99.00 ...
The evidence step loads each row as a dated `sos_filing` fact on the Business with that entity number. Standard library only."""
import datetime as dt, json, re, sys
from pathlib import Path

ROW = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{12})\s+([A-Z][A-Z0-9 &,\-/().']{3,}?)(?=\s+\d+\.\d\d\b|\s*$)", re.M)
ENTITY_LINE = re.compile(r"^\s*(\d{6,8})\s*$", re.M)
ENTITY_LABEL = re.compile(r"(?:entity|charter|registration)\s*(?:number|no\.?|#)\s*[:\-]?\s*(\d{6,8})", re.I)

def rows_of(text, page=1):
    out = []
    for mo, d, y, doc, desc in ROW.findall(text):
        try:
            iso = dt.date(int(y), int(mo), int(d)).isoformat()
        except ValueError:
            continue
        out.append({"date": iso, "doc_id": doc, "description": re.sub(r"\s+", " ", desc).strip(" -"), "page": page})
    return out

def entity_numbers(text):
    return set(ENTITY_LABEL.findall(text)) | set(ENTITY_LINE.findall(text))

def main():
    a = json.load(sys.stdin)
    work = Path(a["work_dir"])
    rows, nos, seen = [], set(), set()
    for p in sorted((work / "text").glob("*.txt")):
        text = p.read_text(encoding="utf-8", errors="replace")
        pages = re.split(r"--- page (\d+)[^\n]*---", text)
        chunks = [(1, pages[0])] + [(int(pages[i]), pages[i + 1]) for i in range(1, len(pages) - 1, 2)]
        for page, chunk in chunks:
            for r in rows_of(chunk, page):
                if r["doc_id"] not in seen:
                    seen.add(r["doc_id"]); rows.append(r)
            nos |= entity_numbers(chunk)
    if not rows:
        print(json.dumps({"summary": "no Secretary of State filing lines found", "rows": 0})); return
    entity = next(iter(nos)) if len(nos) == 1 else ""
    (work / "sos_filings.json").write_text(json.dumps({"entity_no": entity, "rows": rows}, indent=1))
    print(json.dumps({"summary": f"{len(rows)} filing(s) found" + ("" if entity else "; entity number not certain, so they are listed but not attached"), "rows": len(rows), "entity_no": entity}))

if __name__ == "__main__":
    main()
