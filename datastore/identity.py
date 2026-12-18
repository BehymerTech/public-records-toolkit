"""Is a name in a document the record's person, or someone else with the same name? A deterministic check used before a name match counts.

A name match alone is never identity. Two things in a document can show it is a different person:
- an address printed with the name whose ZIP code is not one the record is tied to (or, for a record with no known address, is outside the
  case's own area, the ZIP areas the case's addresses fall in, and their neighbours);
- a middle name printed with the name that differs from a middle name the record is known by.
`conflict` returns the reason in plain words, or "" when nothing in the document argues against the match. Standard library only."""
import re
from collections import Counter

ADDRESS_FIELDS = ("home_address", "address", "address_on_filing", "standard_address", "parcel_mailing_address", "address_history", "mailing_address", "location")
ZIP = re.compile(r"\b([A-Z]{2})\.?,?\s+(\d{5})(?:-\d{4})?\b")              # "OH 43614", "OH, 45402-1234"
BARE_ZIP = re.compile(r"(?<![\d$.,])(\d{5})(?:-\d{4})?(?![\d,.])")
CITY_ZIP = re.compile(r"\b([A-Z][A-Za-z .'-]{1,30}?),?\s+(?:OH|Ohio|[A-Z]{2})\.?,?\s+(\d{5})\b")
WINDOW = 220                                                                # characters after the name that count as "printed with" it

def zips_in(text):
    return {m.group(2) for m in ZIP.finditer(text or "")}

def known_places(con, entity_id):
    """ZIP codes the record is tied to: its address facts and the Address records linked to it."""
    out = set()
    q = "SELECT value FROM facts WHERE entity_id=? AND field IN (%s)" % ",".join("?" * len(ADDRESS_FIELDS))
    for (v,) in con.execute(q, (entity_id, *ADDRESS_FIELDS)):
        out |= zips_in(v) | set(BARE_ZIP.findall(v or ""))
    for (name,) in con.execute("SELECT e.name FROM links l JOIN entities e ON e.id = CASE WHEN l.a_entity_id=? THEN l.b_entity_id ELSE l.a_entity_id END "
                               "WHERE (l.a_entity_id=? OR l.b_entity_id=?) AND e.type='Address'", (entity_id, entity_id, entity_id)):
        out |= zips_in(name) | set(BARE_ZIP.findall(name or ""))
    return out

def all_places(con):
    """known_places for every record at once: {entity id: set of ZIP codes}."""
    out = {}
    q = "SELECT entity_id, value FROM facts WHERE field IN (%s)" % ",".join("?" * len(ADDRESS_FIELDS))
    for eid, v in con.execute(q, ADDRESS_FIELDS):
        z = zips_in(v) | set(BARE_ZIP.findall(v or ""))
        if z:
            out.setdefault(eid, set()).update(z)
    for a, b, name in con.execute("SELECT l.a_entity_id, l.b_entity_id, e.name FROM links l JOIN entities e ON e.type='Address' AND e.id IN (l.a_entity_id, l.b_entity_id)"):
        z = zips_in(name) | set(BARE_ZIP.findall(name or ""))
        if z:
            for eid in (a, b):
                out.setdefault(eid, set()).update(z)
    return out

def all_middles(con):
    """known_middles for every person at once: {entity id: set of middle names}."""
    names = dict(con.execute("SELECT id, name FROM entities WHERE type='Person'"))
    out = {}
    rows = list(con.execute("SELECT entity_id, value FROM facts WHERE field='full_name'")) + list(con.execute("SELECT entity_id, alias FROM entity_aliases"))
    for eid, v in rows:
        if eid not in names:
            continue
        first, last = _ends(names[eid]); w = _words(v)
        if first and len(w) >= 3 and w[0] == first and w[-1] == last:
            out.setdefault(eid, set()).update(x for x in w[1:-1] if len(x) > 1)
    return out

def case_area(con, at_least=2):
    """The case's own area: ZIP3 prefixes found at least `at_least` times among the case's addresses, each widened by one on either side (ZIP3s of one
    region are numbered together, so a city's suburbs are usually one prefix either side). Empty for a case with no repeated area."""
    c = Counter()
    q = "SELECT value FROM facts WHERE field IN (%s)" % ",".join("?" * len(ADDRESS_FIELDS))
    for (v,) in con.execute(q, ADDRESS_FIELDS):
        for z in zips_in(v) or set(BARE_ZIP.findall(v or "")):
            c[z[:3]] += 1
    for (name,) in con.execute("SELECT name FROM entities WHERE type='Address'"):
        for z in zips_in(name) or set(BARE_ZIP.findall(name or "")):
            c[z[:3]] += 1
    return {f"{int(z) + d:03d}" for z, n in c.items() if n >= at_least for d in (-1, 0, 1) if 0 <= int(z) + d <= 999}

def known_middles(con, entity_id, name):
    """Middle names the record is known by (lower case): from its full_name facts and aliases of three or more words with the same first and last name."""
    first, last = _ends(name)
    out = set()
    rows = [r[0] for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field='full_name'", (entity_id,))]
    rows += [r[0] for r in con.execute("SELECT alias FROM entity_aliases WHERE entity_id=?", (entity_id,))]
    for v in rows:
        w = _words(v)
        if len(w) >= 3 and w[0] == first and w[-1] == last:
            out |= {x for x in w[1:-1] if len(x) > 1}
    return out

def _words(s):
    return [w for w in re.findall(r"[a-z']+", (s or "").lower()) if w not in ("jr", "sr", "ii", "iii", "iv")]

def _ends(name):
    w = _words(name)
    return (w[0], w[-1]) if len(w) >= 2 else ("", "")

def conflict(text, start, end, name, places=(), area=(), middles=()):
    """Why the name found at text[start:end] is probably someone else, or "". `places`: the record's ZIP codes; `area`: the case's ZIP3 prefixes;
    `middles`: middle names the record is known by."""
    after = text[end:end + WINDOW]
    m = CITY_ZIP.search(after) or ZIP.search(after)
    if m:
        z = m.group(2)
        where = " ".join(" ".join(m.group(0).split()).replace(" ,", ",").split()[-4:])   # "Toledo OH 43614", not the street before it
        if places and z not in places and z[:3] not in {p[:3] for p in places}:
            return f"the document gives an address in {where} with the name, and the record's known addresses are elsewhere"
        if not places and area and z[:3] not in area:
            return f"the document gives an address in {where} with the name, outside the case's area, and the record has no known address to compare"
    first, last = _ends(name)
    if middles and first:
        for mm in re.finditer(rf"\b{re.escape(first)}\s+([a-z]+)\.?\s+{re.escape(last)}\b", text.lower()):
            mid = mm.group(1)
            if len(mid) > 1 and not any(k.startswith(mid) or mid.startswith(k) for k in middles):
                return f"the document names \"{first.title()} {mid.title()} {last.title()}\", and the record's middle name is {', '.join(sorted(k.title() for k in middles))}"
    return ""

def check_record(con, entity_id, text):
    """For an AI proposal: does `text` (its quote and value) show the record's name with an address or middle name that is someone else's? Reason or ""."""
    r = con.execute("SELECT name, type FROM entities WHERE id=?", (entity_id,)).fetchone()
    if not r or r[1] != "Person" or not text:
        return ""
    places, area, middles = known_places(con, entity_id), case_area(con), known_middles(con, entity_id, r[0])
    first, last = _ends(r[0])
    m = re.search(rf"\b{re.escape(first)}\b(?:\s+[A-Za-z.]+)?\s+{re.escape(last)}\b", text, re.I) if first else None
    start, end = (m.start(), m.end()) if m else (0, 0)                       # the name not in the quote: an address in it still counts
    return conflict(text, start, end, r[0], places, area, middles)



_SENT_END = re.compile(r"[.!?][\"'”’)\]]*\s+(?=[\"'“‘(\[]?[A-Z0-9])|\n\s*\n|-{3} page \d+ -{3}\s*\n")      # a sentence end, a blank line, or a page marker

_ABBR = {"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "mr", "mrs", "ms", "dr", "st", "no", "inc", "jr", "sr",
         "co", "corp", "ltd", "llc", "vs", "v", "gov", "sen", "rep", "rev", "prof", "gen", "lt", "sgt", "det", "ave", "blvd", "rd", "ste", "dept", "univ", "u.s", "e.g", "i.e", "etc", "approx"}

def _sentence_edges(text, lo, hi):
    """Where sentences break between lo and hi: (end of the sentence, start of the next). A period after an abbreviation ("Dec. 16", "Dr. Lolli")
    or an initial ("Eric D. Walker") is not a break."""
    out = []
    for m in _SENT_END.finditer(text, lo, hi):
        if text[m.start()] == ".":
            w = re.search(r"([\w.]+)$", text[max(0, m.start() - 12):m.start()])
            word = (w.group(1) if w else "").lower()
            if word in _ABBR or (len(word) == 1 and word.isalpha()):
                continue
        out.append((m.start() + (1 if text[m.start()] in ".!?" else 0), m.end()))
    return out

def snippet(text, a, b, before=110, after=150, limit=260):
    """The words around a name found at text[a:b], for a mention: it starts and ends on whole words, at a sentence boundary when one is near,
    with "…" where the passage is cut. Whitespace is collapsed. The name itself is always kept."""
    n = len(text)
    s, e = max(0, a - before), min(n, b + after)
    starts = [x[1] for x in _sentence_edges(text, max(0, s - 80), a)]   # a sentence that starts before the name (looking a little further back for one)
    if starts:
        s = starts[-1]
    else:
        while 0 < s < a and not text[s - 1].isspace():                    # never start inside a word
            s += 1
    ends = [x[0] for x in _sentence_edges(text, b, e)]                  # the first sentence end after the name
    if ends:
        e = ends[0]
    else:
        while b < e < n and not text[e].isspace():                        # never stop inside a word
            e -= 1
    cut_start, cut_end = s > 0 and not starts, e < n and not ends
    left, right, name = text[s:a], text[b:e], " ".join(text[a:b].split())
    lw, rw = left.split(), right.split()
    lsp, rsp = left[-1:].isspace(), right[:1].isspace()                  # keep "**Name**" and "(Name)" joined as the text has them
    out = lambda: " ".join(lw) + (" " if lw and lsp else "") + name + (" " if rw and rsp else "") + " ".join(rw)
    while len(out()) > limit and (lw or rw):                              # still too long: drop whole words from the longer side
        if len(" ".join(rw)) >= len(" ".join(lw)):
            rw.pop(); cut_end = True
        else:
            lw.pop(0); cut_start = True
    return ("…" if cut_start else "") + out() + ("…" if cut_end else "")
