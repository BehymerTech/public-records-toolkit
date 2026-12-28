"""Pay lines in a public body's personnel lists: who, which item, how much. Standard library only.

One reader for every place these lists turn up: a BoardDocs or Diligent agenda page (HTML tables), a personnel sheet (CSV), and the text of a PDF
(pdftotext -layout keeps the columns apart with runs of spaces). Used by us/boarddocs, us/diligent-community and tools/pay-history.

  from_table(rows)   rows of cells under a header with a NAME column ("Vendor Name" is a purchase list, not people)
  from_html(html)    every table of a page
  from_text(text)    lines of text, one page or a whole document (form feeds between pages)
Each returns [{"name": "Last, First", "item", "amounts", "detail", "page"}].

A list often wraps a name inside its cell: "Roe," on one line and "Ada" one or two lines lower, with the next column's words ("Site Contact") beside the surname.
The first name is therefore read from the surname's own column, never across a column gap. A line whose first name or amount cannot be told is left out, not guessed:
a wrong name makes a person who does not exist, and a wrong amount puts someone else's pay on a record. Budget columns printed beside the pay rate
(ACTUAL, BUDGETED, "Spent as of") hold the whole fund's totals and are dropped. An amount here is what a list the body published says, not proof of payment."""
import csv, html as _html, io, re
from html.parser import HTMLParser

MONEY = re.compile(r"\$\s*(?:\d{1,3}\.\d{3}\.\d{2}|\d{1,3}(?:,\s{0,3}\d{3})+(?![\d,])(?:\.\d(?:\s?\d)?(?!\d))?|\d[\d,]*(?:\.\d(?:\s?\d)?(?!\d))?)")       # "$60, 449.00" (a stray space) is one amount; "$104.077.00" (a slip in the list) is kept as printed
ANY_MONEY = re.compile(MONEY.pattern + r"|\$\s*-(?!\d)")                        # "$ -" is an empty budget cell: counted, never kept
BUDGET = re.compile(r"\b(?:actual|(?:amount )?budget(?:ed)?|spent|expended|encumbered|balance|remaining)\b", re.I)
WORD = re.compile(r"\b(new hire|hire|rehire|resign\w*|retire\w*|salary|supplemental|step \d+|annually|hourly|stipend|contract|leave of absence|transfer|change of (?:salary|assignment|contract)|appoint\w*|extra duty|NTE)\b", re.I)
SUR = r"[A-Z][A-Za-z'’\-]+(?: (?!Jr\b|Sr\b|II|IV)[A-Z][A-Za-z'’\-]+)?(?: (?:Jr|Sr|II|III|IV)\b\.?)?"
SURNAME = re.compile(rf"^(\s*(?:(?P<item>[A-Z]{{1,3}}\d{{1,3}}|\d{{1,3}})\s+)?)(?P<sur>-?{SUR}),(?=\s|$)")
PARTICLE = re.compile(r"\*?(Le|La|De|Del|Della|Di|Da|Du|Van|Von|St\.?|Saint|El|Al|Mac|Mc)")
TAIL = ("II", "III", "IV", "Jr", "Jr.", "Sr", "Sr.")
GIVEN = re.compile(r"[A-Z][A-Za-z'’\-]+")
ITEM = re.compile(r"^\s*([A-Z]{1,3}\d{1,3}|\d{1,3})(?=\s)")
CELL_NAME = re.compile(rf"^({SUR}),\s*([A-Z][A-Za-z'’\-]+)")
PLAIN_NAME = re.compile(r"^([A-Z][A-Za-z'’\-]+) ([A-Z][A-Za-z'’\-]+)$")
HEAD = re.compile(r"\bNAME\b")
SECTION = re.compile(r"^\s*(?:[A-Z][A-Z '&/\-]{5,}|(?:Superintendent'?s? )?Recommend\w*\b.*|Action, Information.*|[A-Z]\. .*)\s*$")
# Words that start a job title, an action or a place in these lists and are not first names: the last check, for text whose columns were lost.
NOT_GIVEN = set("""site contact substitute extra duty head new hire rehire lead associate assistant school teacher step band principal vice interim acting director coordinator coach high middle
elementary supplemental temporary permanent bus driver food service night day building district annual hourly custodian paraprofessional nurse counselor psychologist clerical secretary
administration administrator athletic academic boys girls long term longterm change salary contract summer after volunteer adjunct human student inc llc""".split())
NOT_SURNAME = set("analyst advisor coordinator director manager specialist teacher principal assistant recommendation superintendent treasurer".split())
REACH = 3                                # lines away an amount may sit from the name it belongs to
SIDE = 3                                 # columns a wrapped first name may be off from its surname

def _sq(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()

def _amounts(s):
    return " ".join(re.sub(r"\s+", "", m).rstrip(",") for m in MONEY.findall(s))

def _given_ok(w):
    return bool(w) and w.lower() not in NOT_GIVEN and not (w.isupper() and len(w) > 1)

# ---- tables

def from_table(rows, page=1):
    out, head, first, skip, section = [], None, None, set(), ""
    for row in rows:
        cells = [_sq(c) for c in row]
        full = [c for c in cells if c]
        if not full:
            continue
        up = [c.upper().rstrip(":") for c in cells]
        col = next((i for i, c in enumerate(up) if c in ("NAME", "EMPLOYEE", "EMPLOYEE NAME")), None)
        if col is None and "RECOMMENDATION" in up and any(c in ("RATE", "SALARY") for c in up):      # some lists head the name column "RECOMMENDATION"
            col = up.index("RECOMMENDATION")
        if col is not None and len(full) > 1:
            head, first = col, None
            skip = {i for i, c in enumerate(cells) if BUDGET.search(c)}; continue
        if "LAST NAME" in up and "FIRST NAME" in up:
            head, first = up.index("LAST NAME"), up.index("FIRST NAME")
            skip = {i for i, c in enumerate(cells) if BUDGET.search(c)}; continue
        if any("VENDOR" in c for c in up) and len(full) > 1:
            head = None; continue
        if len(full) == 1:
            if full[0].isupper():
                section = full[0]
            continue
        if head is None or head >= len(cells):
            continue
        m = CELL_NAME.match(cells[head] if first is None or first >= len(cells) else f"{cells[head].rstrip(',')}, {cells[first]}")
        if not m and first is None and (p := PLAIN_NAME.match(cells[head])) and any(ITEM.match(c + " ") for c in cells[:head]):
            m = CELL_NAME.match(f"{p.group(2)}, {p.group(1)}")                       # "Ada Roe" in a numbered row's name column
        rest = [c for i, c in enumerate(cells) if c and i not in skip and i not in (head, first) and not (i < head and ITEM.match(c + " "))]
        money = _amounts(" ".join(rest))
        if not m or not _given_ok(m.group(2)) or m.group(1).split()[-1].lower() in NOT_SURNAME or not money:
            continue
        item = next((c for c in cells[:head] if ITEM.match(c + " ")), "")
        out.append({"name": f"{m.group(1)}, {m.group(2)}", "item": item, "amounts": money, "page": page,
                    "detail": " | ".join(([section.capitalize()] if section else []) + rest)[:300]})
    return out

class _Tables(HTMLParser):
    """The rows of a page's innermost tables, as cell texts."""
    def __init__(self):
        super().__init__(convert_charrefs=True); self.stack, self.tables = [], []
    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append({"rows": [], "cell": None})
        elif self.stack:
            t = self.stack[-1]
            if tag == "tr":
                t["rows"].append([]); t["cell"] = None
            elif tag in ("td", "th"):
                if not t["rows"]:
                    t["rows"].append([])
                t["rows"][-1].append(""); t["cell"] = True
            elif tag in ("br", "p", "div", "li"):
                self.handle_data(" ")
    def handle_endtag(self, tag):
        if tag == "table" and self.stack:
            self.tables.append(self.stack.pop()["rows"])
        elif tag in ("td", "th", "tr") and self.stack:
            self.stack[-1]["cell"] = None
    def handle_data(self, data):
        if self.stack and self.stack[-1]["cell"]:
            self.stack[-1]["rows"][-1][-1] += data

def from_html(text):
    p = _Tables(); p.feed(text or ""); p.close()
    return [r for t in p.tables for r in from_table(t)]

def from_csv(text):
    return from_table(csv.reader(io.StringIO(text)))

# ---- text

def _segments(line):
    """[(column, words)] of a line, split where two or more spaces open a column gap."""
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]

def _word_at(line, col):
    """The word starting at a column (give or take SIDE), when a gap, the line's start or an item number stands before it."""
    best = None
    for m in re.finditer(r"\S+", line):
        before = line[:m.start()]
        if abs(m.start() - col) <= SIDE and (not before.strip() or before.endswith("  ") or re.fullmatch(r"\s*(?:[A-Z]{1,3}\d{1,3}|\d{1,3})\s+", before)):
            if best is None or abs(m.start() - col) < abs(best.start() - col):
                best = m
    return best.group(0) if best else ""

def _names(lines):
    """Every name cell: {"name", "item", "top", "end", "col"} (top and end are the first and last line the name covers); None for a surname whose first name is not there."""
    out = []
    for i, line in enumerate(lines):
        m = SURNAME.match(line)
        if not m:
            continue
        col, after = m.start("sur"), line[m.end():]
        g = re.match(r" ?(\S+)", after)
        given, end = "", i
        if g:
            w = GIVEN.match(g.group(1))
            given = w.group(0) if w and not g.group(1).endswith(",") else ""      # "Ready, Set, Grow" is a programme
        else:                                                                    # a column gap (or nothing) follows the comma: the first name is below, in this column
            for j in range(i + 1, min(i + 1 + REACH, len(lines))):
                if SURNAME.match(lines[j]) or SECTION.match(lines[j]) or (m.group("item") and ITEM.match(lines[j])):      # the next item is the next person
                    break
                w = GIVEN.match(_word_at(lines[j], col))
                if w:
                    given, end = w.group(0), j
                    break
        sur, top = m.group("sur"), i
        for j in range(i - 1, max(-1, i - 3), -1):                                # "Roe-" above "Example,": one surname broken at its hyphen
            w = _word_at(lines[j], col)
            if w:
                if re.fullmatch(r"[A-Z][A-Za-z'’]+-", w):
                    sur, top = w + sur.lstrip("-"), j
                elif sur.startswith("-") and re.fullmatch(r"[A-Z][A-Za-z'’]+", w):      # "Roe" above "-Example,"
                    sur, top = w + sur, j
                elif PARTICLE.fullmatch(w) or (sur in TAIL and GIVEN.fullmatch(w)):     # "Le" above "Roe,"; "Roe" above "II,"
                    sur, top = w.lstrip("*") + " " + sur, j
                break
        if sur in TAIL or sur.startswith("-"):
            given = ""                                                            # half a surname: whose it is cannot be told
        item = m.group("item") or next((x.group(1) for j in range(top, end + 1) if (x := ITEM.match(lines[j]))), "")
        out.append({"name": f"{sur}, {given}" if _given_ok(given) and sur.split()[-1].lower() not in NOT_SURNAME else None, "item": item, "top": top, "end": end, "col": col, "from": m.end() if end == i else None})
    return out

def _detail(lines, r, cols_from):
    """The other cells of a wrapped row, each put back together from the lines it was broken over."""
    groups = []
    for line in lines:
        for c, words in _segments(line):
            if c < cols_from:
                continue
            e = c + len(words)
            g = next((g for g in groups if c < g[1] and e > g[0]), None)
            if g:
                g[0], g[1] = min(g[0], c), max(g[1], e); g[2].append(words)
            else:
                groups.append([c, e, [words]])
    return " | ".join(" ".join(g[2]) for g in sorted(groups, key=lambda g: g[0]))

def from_text(text):
    out = []
    budget, at = 0, 0                                                             # how many budget columns the list has, and where the first one starts
    table = False                                                                # under a header with NAME in it (carried over a page break)
    for page, body in enumerate((text or "").split("\f"), 1):
        lines = body.expandtabs(8).splitlines()
        names = _names(lines)
        under = []
        cols = []
        for i, line in enumerate(lines):
            if HEAD.search(line) and not MONEY.search(line):
                table = "vendor" not in line.lower()
                if "  " in line.strip():
                    hits = sorted((c, c + len(w), len(BUDGET.findall(w))) for x in lines[max(0, i - 2):i + 3] if not MONEY.search(x) for c, w in _segments(x) if BUDGET.search(w) and len(w) < 60)
                    spans = []
                    for a, b, n in hits:                                          # a heading broken over lines ("$ Amount" / "Budgeted") is one column
                        if spans and a < spans[-1][1]:
                            spans[-1][1], spans[-1][2] = max(b, spans[-1][1]), max(n, spans[-1][2])
                        else:
                            spans.append([a, b, n])
                    budget, at = sum(x[2] for x in spans), (spans[0][0] if spans else 0)
                else:
                    budget, at = len(BUDGET.findall(line)), 0
            elif re.search(r"\bvendor name\b", line, re.I):
                table = False
            under.append(table); cols.append((budget, at))
        cover = {j: k for k, r in enumerate(names) for j in range(r["top"], r["end"] + 1)}
        extra = {}
        for j, line in enumerate(lines):                                         # an amount on a line of its own belongs to the nearest name; between two, to neither
            if j in cover or not MONEY.search(line) or len(_segments(line)) > 6:
                continue
            near = []
            for k, r in enumerate(names):
                d = r["top"] - j if j < r["top"] else j - r["end"]
                lo, hi = (j, r["top"]) if j < r["top"] else (r["end"], j)
                if d <= REACH and not any(SECTION.match(x) or HEAD.search(x) for x in lines[lo:hi + 1]):
                    near.append((d, k))
            near.sort()
            if near and (len(near) == 1 or near[0][0] < near[1][0]):
                extra.setdefault(near[0][1], []).append(j)
        for k, r in enumerate(names):
            if not r["name"]:
                continue
            core = list(range(r["top"], r["end"] + 1))
            flat = "  " not in lines[r["top"]].strip()
            use = core
            nb, start = cols[r["top"]]
            def pay(js):
                """The amounts on these lines without the budget columns."""
                found = [(m.start(), m.group(0)) for j in js for m in ANY_MONEY.finditer(lines[j])]
                if nb and len(found) >= nb:
                    found = found[:len(found) - nb]
                elif nb and start:
                    found = [x for x in found if x[0] < start - 12]
                return " ".join(re.sub(r"\s+", "", x) .rstrip(",") for _, x in found if not x.endswith("-"))
            money = pay(core)
            if not money:
                if flat or not extra.get(k):
                    continue
                far = min(abs(j - (r["top"] if j < r["top"] else r["end"])) for j in extra[k])
                more = [j for j in extra[k] if abs(j - (r["top"] if j < r["top"] else r["end"])) == far]
                use = sorted(core + more)
                money = _amounts(" ".join(lines[j] for j in more))
            got = [lines[j] for j in use]
            if len(use) == 1:
                rest = lines[r["top"]][r["from"]:]
                rest = re.sub(r"^\s*\S+\s*", "", rest, count=1)
                detail = _sq(rest)
            else:
                width = max((len(x) for x in (r["name"].split(", "))), default=0)
                detail = _detail(got, r, r["col"] + min(width, 6) + 1)
            if not money or not (under[r["top"]] or WORD.search(" ".join(got))):
                continue
            out.append({"name": r["name"], "item": r["item"], "amounts": money, "detail": detail[:300], "page": page})
    return out

def digits(amounts):
    """An amount string reduced to its numbers, so "$ 1,000.00" and "$1000" compare equal."""
    return tuple(f"{float(x.replace(',', '')):.2f}" for x in re.findall(r"\d[\d,]*(?:\.\d+)?", amounts or ""))

def unique(rows):
    """The same line printed in an agenda and again in its attachment, once: same name and amounts, and the same item number when both print one."""
    out = []
    for r in rows:
        same = [x for x in out if x["name"].lower() == r["name"].lower() and digits(x["amounts"]) == digits(r["amounts"]) and x.get("file") != r.get("file")
                and (not x["item"] or not r["item"] or x["item"] == r["item"])]
        if not same:
            out.append(r)
    return out

# ---- for the connectors

def collect(files, day, url=""):
    """Rows of one meeting. files: [(file name, kind, content, url)], kind html, csv or text, the agenda first."""
    rows = []
    for fname, kind, content, link in files:
        for r in {"html": from_html, "csv": from_csv, "text": from_text}[kind](content):
            rows.append({**r, "date": day, "file": fname, "url": link or url})
    return unique(rows)

def facts(rows, key, who="known"):
    """pay_event facts for a connector's output. who="known" marks them known_only: the runner adds them to people the case already holds and creates nobody."""
    if who == "no":
        return []
    return [{"entity_type": "Person", "name": r["name"], "field": "pay_event", "value": r["amounts"], "date": r["date"], "url": r["url"],
             "note": f"{r['detail']} [{r['file']}{', item ' + r['item'] if r['item'] else ''}{', page ' + str(r['page']) if r['page'] > 1 else ''}]"[:1500],
             "record_ref": f"{key}:{r['date']}:{i}", **({"known_only": True} if who == "known" else {})} for i, r in enumerate(rows)]

def sheet(rows):
    """Every row found, as a CSV kept with the evidence, so people the case does not hold can still be searched."""
    f = io.StringIO(); w = csv.writer(f); w.writerow(["date", "item", "name", "amounts", "detail", "file", "page"])
    for r in rows:
        w.writerow([r["date"], r["item"], r["name"], r["amounts"], r["detail"], r["file"], r["page"]])
    return f.getvalue()
