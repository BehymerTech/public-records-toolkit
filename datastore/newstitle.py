"""Titles for news articles: a capture of a news site is titled with the outlet, the date printed on the article and its headline,
for example  Northwind Gazette, Dec. 18, 2026: "Riverton board member barred from permit after ruling".

Everything is read from the capture itself: the article's address (the capture's source address, or the address a browser prints at the top
of a saved page), the page or PDF title with the site's suffix taken off ("Headline | Local | northwindgazette.com"), and the first date printed
near the top. The headline is used only if it also appears in the article text, so a site's generic title never becomes the evidence title.
Standard library only."""
import html, re, shutil, subprocess
from urllib.parse import urlparse

# Hosts that publish news, with the name to show. A host ends with one of these (www. and sub-sites included).
# A case adds its own (local papers and stations, blogs it treats as news) in config/news-sites.yaml, one "host: Name" per line.
OUTLETS = {
    "apnews.com": "Associated Press", "reuters.com": "Reuters", "nytimes.com": "New York Times", "washingtonpost.com": "Washington Post",
    "wsj.com": "Wall Street Journal", "usatoday.com": "USA Today", "nbcnews.com": "NBC News", "cbsnews.com": "CBS News", "abcnews.go.com": "ABC News",
    "cnn.com": "CNN", "foxnews.com": "Fox News", "npr.org": "NPR", "politico.com": "Politico", "axios.com": "Axios", "propublica.org": "ProPublica",
    "chalkbeat.org": "Chalkbeat", "the74million.org": "The 74", "edweek.org": "Education Week", "bloomberg.com": "Bloomberg", "theguardian.com": "The Guardian",
}

def outlets(case_dir=None):
    """The news sites for a case: the built-in list plus config/news-sites.yaml in the case folder."""
    out = dict(OUTLETS)
    if case_dir:
        from pathlib import Path
        p = Path(case_dir) / "config" / "news-sites.yaml"
        if p.exists():
            import yaml
            extra = yaml.safe_load(p.read_text()) or {}
            out.update({str(k).lower().strip(): str(v).strip() for k, v in extra.items() if k and v})
    return out

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
SHOW = ["Jan.", "Feb.", "March", "April", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec."]   # AP style
_URL = re.compile(r"https?://[^\s\"'<>)\]]+", re.I)
_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(20\d\d|19\d\d)\b")
_ISO = re.compile(r"\b(20\d\d|19\d\d)-(\d\d)-(\d\d)\b")
_URLDATE = re.compile(r"/(20\d\d)/(\d\d)/(\d\d)/")


def outlet(url, sites=None):
    """The outlet's name for a news site's address, else ''. `sites` is outlets(case_dir); the built-in list when not given."""
    host = (urlparse(url or "").hostname or "").lower()
    for h, name in (sites or OUTLETS).items():
        if host == h or host.endswith("." + h):
            return name
    return ""

def article_url(source_url="", text="", sites=None):
    """The article's address: the capture's own, else the first news-site address printed near the top of a saved page."""
    if outlet(source_url, sites):
        return source_url
    for m in _URL.finditer((text or "")[:3000]):
        if outlet(m.group(0), sites):
            return m.group(0).rstrip(".,;")
    return ""

def _squash(s):
    return re.sub(r"\W+", " ", s or "").strip().lower()

def headline(meta_title, text, site=""):
    """The headline from a page or PDF title, with the site's suffix taken off ("Headline | Local | northwindgazette.com", "Headline - Channel 9"),
    kept only when it appears in the article text. '' when nothing fits."""
    t = re.sub(r"\s+", " ", html.unescape(meta_title or "")).strip()
    if not t:
        return ""
    parts = [p.strip() for p in re.split(r"\s+[|–—]\s+|\s+-\s+", t) if p.strip()]
    site_words = _squash(site)
    def site_like(p):                                        # "northwindgazette.com", "Northwind Gazette", "Local": the site's name or a section
        q = _squash(p)
        return "." in p and " " not in p.strip() or (q and (q in site_words or site_words in q)) or len(p.split()) <= 2
    while len(parts) > 1 and site_like(parts[-1]):
        parts.pop()
    body = _squash(text)
    for i in range(len(parts), 0, -1):                       # the longest leading run of parts that the text contains
        cand = " - ".join(parts[:i]) if i > 1 else parts[0]
        if len(cand.split()) >= 3 and _squash(cand) in body:
            return cand
    return ""

def published(text, url=""):
    """The article's date as YYYY-MM-DD: the first date printed near the top, else one in the address. '' when none."""
    head = (text or "")[:2500]
    m = _DATE.search(head)
    if m:
        return f"{m.group(3)}-{MONTHS.index(m.group(1)[:3].lower()) + 1:02d}-{int(m.group(2)):02d}"
    m = _ISO.search(head) or _URLDATE.search(url or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""

def show_date(iso):
    y, mth, d = iso.split("-")
    return f"{SHOW[int(mth) - 1]} {int(d)}, {y}"

def title(source_url="", meta_title="", text="", sites=None):
    """The evidence title for a news article, or '' when the capture is not one (not a known news site, or no headline the text confirms)."""
    url = article_url(source_url, text, sites)
    name = outlet(url, sites)
    if not name:
        return ""
    h = headline(meta_title, text, name)
    if not h:
        return ""
    d = published(text, url)
    return f'{name}, {show_date(d)}: "{h}"' if d else f'{name}: "{h}"'

def pdf_title(path):
    """A PDF's own Title (browsers save the page title there), else ''. Uses pdfinfo when installed, else reads an uncompressed Info entry."""
    if shutil.which("pdfinfo"):
        try:
            out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=20).stdout
            m = re.search(r"^Title:\s*(.+)$", out, re.M)
            if m:
                return m.group(1).strip()
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        raw = open(path, "rb").read(2_000_000)
    except OSError:
        return ""
    m = re.search(rb"/Title\s*\(((?:\\.|[^\\)])*)\)", raw)
    return m.group(1).decode("latin-1").replace("\\(", "(").replace("\\)", ")") if m else ""


def _meta_titles(case_dir, folder):
    """The page or PDF titles stored in an evidence item's original files."""
    from pathlib import Path
    out = []
    for f in sorted((Path(case_dir) / (folder or "") / "originals").glob("*")) if folder else []:
        low = f.name.lower()
        if low.endswith(".pdf"):
            out.append(pdf_title(f))
        elif low.endswith((".html", ".htm")):
            m = re.search(r"<title[^>]*>(.*?)</title>", f.read_text(encoding="utf-8", errors="replace")[:200000], re.S | re.I)
            if m:
                out.append(re.sub(r"\s+", " ", m.group(1)).strip())
    return [m for m in out if m]

def retitle(con, case_dir, ev_id, actor=""):
    """Title an existing evidence item as a news article when it is one (one article: a news-site address and a page or PDF title the text confirms).
    Updates the title and the heading of its summary and logs the change in its chain of custody. Returns the new title, or '' when nothing changed.
    The caller commits."""
    r = con.execute("SELECT title, source_location, folder, content_md FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if not r:
        return ""
    old, src, folder, md = r
    body = "\n".join(x[0] for x in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND text_md IS NOT NULL AND text_md!=''", (ev_id,)))[:40000]
    sites = outlets(case_dir)
    url = article_url(src if str(src or "").startswith("http") else "", body, sites)
    if not url:
        return ""
    new = next((t for t in (title(url, m, body, sites) for m in _meta_titles(case_dir, folder)) if t), "")
    if not new or new == old:
        return ""
    md = md or ""
    if md.startswith("# "):
        first, _, rest = md.partition("\n")
        md = f"# {new}\n" + (f"Earlier title: {first[2:]}\n" if first[2:] != new else "") + rest
    con.execute("UPDATE evidence SET title=?, content_md=?, updated=datetime('now') WHERE ev_id=?", (new, md, ev_id))
    from . import ingest
    ingest.add_event(con, ev_id, "retitled", old=old, new=new, rule="news article title (datastore/newstitle.py)", by=actor or "")
    return new

def retitle_all(con, case_dir, actor=""):
    """retitle() every evidence item. Returns {ev_id: new title} for the ones changed. The caller commits."""
    out = {}
    for (ev,) in con.execute("SELECT ev_id FROM evidence ORDER BY ev_id").fetchall():
        t = retitle(con, case_dir, ev, actor)
        if t:
            out[ev] = t
    return out
