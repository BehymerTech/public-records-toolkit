"""Do two records' pay histories line up? Evidence for deciding whether two possible duplicates are one person.

Each `pay_event` fact is a line from a board personnel list or a salary file: a job category, an action (New Hire, Rehire, Change of Contract, Supplemental ...),
a date, a building, a position and a pay rate, followed by the document it came from in square brackets. align() compares the lines of two records:
  same line      the same action, date, building and rate under both names, from different documents. One person's line repeated in an agenda and its attachment.
  continuing     same job category and building (or position) within about a year, for example a hire under one name and a contract change under the other.
  listed apart   both names have a line on the same date in the SAME document, which suggests two people (one person can hold two jobs, so this is a hint, not proof).
Verdicts: "lines up" (a same line, or several continuing ones, and nothing against), "consistent" (one continuing link), "separate" (listed apart), "no overlap"."""
import datetime as dt, re

ACTIONS = [("New Hire", "hire"), ("Rehire", "hire"), ("Change of Contract", "change"), ("Change of Assignment", "change"), ("Change", "change"), ("Supplemental Contract", "supplemental"),
           ("Supplemental", "supplemental"), ("Resignation", "end"), ("Retirement", "end"), ("Termination", "end"), ("Non-Renew", "end"), ("Transfer", "change")]
DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})")
RATE = re.compile(r"\$\s?[\d,]+(?:\.\d+)?")
SRC = re.compile(r"\[([^\]]+)\]\s*$")

def _date(m):
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y += 2000 if y < 100 else 0
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None

def parse(note, value, date):
    """One pay_event as a dict, or None when it has no recognisable action."""
    note = note or ""
    src = (SRC.search(note) or [None, ""])[1]
    body = SRC.sub("", note).strip()
    act = next(((a, k) for a, k in ACTIONS if re.search(re.escape(a), body, re.I)), None)
    if not act:
        return None
    m = DATE.search(body)
    when = _date(m) if m else None
    if when is None and date:
        try: when = dt.date.fromisoformat(date)
        except ValueError: when = None
    cat = re.match(r"\s*\(?([A-Z][A-Z &/-]{3,40}?)\s*(?:" + "|".join(re.escape(a) for a, _ in ACTIONS) + ")", body)
    after = body[m.end():] if m else body
    after = re.sub(RATE, " ", after)
    after = re.sub(r"\b(Hourly|Annually|NTE \d+( Hrs)?|/\s*hr|\d{3})\b", " ", after, flags=re.I)
    place = re.sub(r"\s+", " ", after).strip(" -")[:80].lower()
    rate = (RATE.search(body) or [value or ""])[0] if RATE.search(body) else (value or "")
    return {"action": act[0], "kind": act[1], "date": when, "cat": (cat.group(1).strip().lower() if cat else ""), "place": place, "rate": re.sub(r"[\s,]", "", rate), "src": src}

def events(con, eid):
    out = []
    for value, note, date, url in con.execute("SELECT value, note, date, source_url FROM facts WHERE entity_id=? AND field='pay_event'", (eid,)):
        p = parse(note, value, date)
        if p:
            p["doc"] = url or p["src"]          # the document itself: many meetings attach a file with the same name ("HR.pdf"), so the name alone is not one document
            out.append(p)
    return out

def timeline(con, eids, limit=80):
    """Every pay line of the given records in date order: [{"entity", "date", "action", "place", "rate", "src", "note"}]. Lines with no recognisable action keep their raw text."""
    out = []
    for eid in eids:
        for value, note, date in con.execute("SELECT value, note, date FROM facts WHERE entity_id=? AND field='pay_event'", (eid,)):
            p = parse(note, value, date)
            d = p["date"].isoformat() if p and p["date"] else (date or "")
            out.append({"entity": eid, "date": d, "action": p["action"] if p else "", "cat": p["cat"] if p else "", "place": p["place"] if p else "", "rate": (p["rate"] if p else value) or value or "",
                        "src": (p["src"] if p else SRC.search(note or "") and SRC.search(note).group(1)) or "", "note": (note or "")[:160]})
    out.sort(key=lambda r: (r["date"] or "9999", r["entity"]))
    return out[:limit], max(0, len(out) - limit)

def align(ea, eb):
    """Compare two lists of parsed events. Returns {"verdict", "reasons": [...], "score"}."""
    same, cont, apart = [], [], []
    for x in ea:
        for y in eb:
            if x["date"] is None or y["date"] is None:
                continue
            dx, dy = x.get("doc") or x["src"], y.get("doc") or y["src"]
            if dx and dx == dy:
                if x["date"] == y["date"] and x["kind"] != "supplemental":
                    apart.append((x, y))
                continue
            if (x["action"], x["date"], x["rate"], x["place"]) == (y["action"], y["date"], y["rate"], y["place"]):
                same.append((x, y)); continue
            if x["cat"] and x["cat"] == y["cat"] and x["place"] and (x["place"] == y["place"] or x["place"][:12] == y["place"][:12]) and abs((x["date"] - y["date"]).days) <= 400 and x["kind"] != "supplemental":
                cont.append((x, y))
    reasons = []
    if apart:
        x, y = apart[0]
        reasons.append(f"both names have a {x['action']} line on {x['date']} in the same document ({x['src'][:50]}), which suggests two people")
    if same:
        x, y = same[0]
        reasons.append(f"the same {x['action']} line ({x['date']}, {x['rate'] or 'no rate'}) appears under both names in different documents" + (f" (+{len(same) - 1} more)" if len(same) > 1 else ""))
    if cont:
        x, y = cont[0]
        reasons.append(f"{x['cat']} at the same place within a year ({x['date']} and {y['date']})" + (f" (+{len(cont) - 1} more)" if len(cont) > 1 else ""))
    if apart:
        verdict = "separate"
    elif same or len(cont) >= 3:
        verdict = "lines up"
    elif cont:
        verdict = "consistent"
    else:
        verdict = "no overlap"
        reasons = ["no pay lines in common"] if ea and eb else ["one or both records have no pay history"]
    return {"verdict": verdict, "reasons": reasons, "score": 3 * len(same) + len(cont) - 3 * len(apart)}
