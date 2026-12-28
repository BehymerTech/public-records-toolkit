#!/usr/bin/env python3
"""Pay-record finder (pipeline step after OCR). stdin: {"file", "work_dir", "date"?, "min_rows"?}; stdout: a short JSON summary.
Reads work_dir/text/*.txt and writes work_dir/pay_events.json: {"date", "rows": [{name, item, detail, amounts, page}]}. The evidence step then
loads each row as a pay_event fact on the person (found or created by name; same-name people are never merged). The reading itself is datastore/payrows.py.
Standard library only."""
import datetime as dt, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from datastore import payrows          # one reader for every place a personnel list turns up

MONTHS = "january february march april may june july august september october november december".split()
NUMERIC = re.compile(r"(?<!\d)(\d{1,2})[/_-](\d{1,2})[/_-](\d{4})(?!\d)")
WRITTEN = re.compile(r"\b(" + "|".join(m.capitalize() for m in MONTHS) + r")\.? (\d{1,2}),? (\d{4})\b")
ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")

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

def main():
    a = json.load(sys.stdin)
    work = Path(a["work_dir"])
    files = sorted((work / "text").glob("*.txt"))
    texts = [(p.name, p.read_text(encoding="utf-8", errors="replace")) for p in files]
    src = Path(a["file"])
    if src.suffix.lower() == ".csv" and src.is_file():
        rows = payrows.from_csv(src.read_text(encoding="utf-8", errors="replace"))
    else:
        rows = payrows.from_text("\f".join(t for _, t in texts))          # one text file per page
    date = a.get("date") or find_date(Path(a["file"]).name, *[t[:3000] for _, t in texts])
    need = int(a.get("min_rows") or 3)
    keep = rows if len(rows) >= need else []
    (work / "pay_events.json").write_text(json.dumps({"date": date, "rows": keep}, indent=1))
    print(json.dumps({"summary": f"{len(keep)} pay record(s) found" + (f", document date {date}" if date and keep else "") + (f" ({len(rows)} candidate lines were fewer than the {need} needed, so none were kept)" if rows and not keep else ""),
                      "rows": len(keep), "date": date}))

if __name__ == "__main__":
    main()
