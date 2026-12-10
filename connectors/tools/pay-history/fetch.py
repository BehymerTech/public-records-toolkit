#!/usr/bin/env python3
"""Pay-record finder (pipeline step after OCR). stdin: {"file", "work_dir", "date"?, "min_rows"?}; stdout: a short JSON summary.
Reads work_dir/text/*.txt and writes work_dir/pay_events.json: {"date", "rows": [{name, item, detail, amounts, page}]}. The evidence step then
loads each row as a pay_event fact on the person (found or created by name; same-name people are never merged). Standard library only."""
import datetime as dt, json, re, sys
from pathlib import Path

NAME = re.compile(r"\b([A-Z][A-Za-z'\-]+(?: [A-Z][A-Za-z'\-]+)?(?: (?:Jr|Sr|II|III|IV)\.?)?), ([A-Z][A-Za-z'\-]+)\*?")
MONEY = re.compile(r"\$\s?[\d,]+(?:\.\d\d)?")
WORD = re.compile(r"\b(new hire|hire|rehire|resign\w*|retire\w*|salary|supplemental|step \d+|annually|hourly|stipend|contract|leave of absence|transfer|change of (?:salary|assignment)|appoint\w*|NTE)\b", re.I)
MONTHS = "january february march april may june july august september october november december".split()
NUMERIC = re.compile(r"(?<!\d)(\d{1,2})[/_-](\d{1,2})[/_-](\d{4})(?!\d)")
WRITTEN = re.compile(r"\b(" + "|".join(m.capitalize() for m in MONTHS) + r")\.? (\d{1,2}),? (\d{4})\b")
ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")

def norm(s):
    return re.sub(r"\s+", " ", s).strip()

def find_date(*texts):
    for t in texts:
        for rx, order in ((ISO, "ymd"), (NUMERIC, "mdy"), (WRITTEN, "wmdy")):
            for m in rx.finditer(t):
                g = m.groups()
                try:
                    if order == "ymd":
                        y, mo, d = int(g[0]), int(g[1]), int(g[2])
                    elif order == "mdy":
                        mo, d, y = int(g[0]), int(g[1]), int(g[2])
                    else:
                        mo, d, y = MONTHS.index(g[0].lower()) + 1, int(g[1]), int(g[2])
                    return dt.date(y, mo, d).isoformat()
                except ValueError:
                    continue
    return ""

def rows_from(text, page):
    out = []
    for line in text.splitlines():
        m = NAME.search(line)
        if not m:
            continue
        rest = line[m.end():]
        if not MONEY.search(rest) or not WORD.search(line):
            continue
        item = (re.match(r"\s*([A-Z]{1,2}\d{1,3}|\d{1,3})\s", line) or [None, ""])[1]
        out.append({"name": f"{m.group(1)}, {m.group(2)}", "item": item, "detail": norm(rest)[:300], "amounts": " ".join(MONEY.findall(rest)), "page": page})
    return out

def main():
    a = json.load(sys.stdin)
    work = Path(a["work_dir"])
    files = sorted((work / "text").glob("*.txt"))
    texts = [(p.name, p.read_text(encoding="utf-8", errors="replace")) for p in files]
    rows = []
    for i, (name, t) in enumerate(texts, 1):
        rows += rows_from(t, i)
    date = a.get("date") or find_date(Path(a["file"]).name, *[t[:3000] for _, t in texts])
    need = int(a.get("min_rows") or 3)
    keep = rows if len(rows) >= need else []
    (work / "pay_events.json").write_text(json.dumps({"date": date, "rows": keep}, indent=1))
    print(json.dumps({"summary": f"{len(keep)} pay record(s) found" + (f", document date {date}" if date and keep else "") + (f" ({len(rows)} candidate lines were fewer than the {need} needed, so none were kept)" if rows and not keep else ""),
                      "rows": len(keep), "date": date}))

if __name__ == "__main__":
    main()
