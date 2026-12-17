"""Plain text out of a downloaded document, for searching. Standard library only, plus pdftotext (poppler) for PDFs when it is installed.

text(data, name) -> (text, mode): mode says how the text was got ("pdf", "docx", "xlsx", "pptx", "csv", "html", "text") or why there is none
("no text layer" for a scanned PDF, which the OCR tool can read later; "pdftotext missing"; "unsupported"). PDF pages are separated by a
form feed (\\f), so a page number is the count of form feeds before a match plus one."""
import html as _html, io, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_CHARS = 2_900_000                     # under ingest.TEXT_CAP (bytes), so the text is kept in the database

def _xml_text(xml, para_tags):
    out, cur = [], []
    for el in ET.fromstring(xml).iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "t" and el.text:
            cur.append(el.text)
        elif tag == "tab":
            cur.append("\t")
        if tag in para_tags and cur:
            out.append("".join(cur)); cur = []
    if cur:
        out.append("".join(cur))
    return "\n".join(out)

def _docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = ["word/document.xml"] + sorted(n for n in z.namelist() if re.match(r"word/(header|footer|footnotes)\d*\.xml$", n))
        return "\n".join(_xml_text(z.read(p), {"p"}) for p in parts if p in z.namelist())

def _pptx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.search(r"(\d+)\.xml", n).group(1)))
        return "\f".join(_xml_text(z.read(s), {"p"}) for s in slides)

def _xlsx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")):
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        sheets = []
        for s in sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
            rows = []
            for row in ET.fromstring(z.read(s)).iter():
                if not row.tag.endswith("}row"):
                    continue
                cells = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    v = next((x.text for x in c.iter() if x.tag.endswith("}v") or x.tag.endswith("}t")), None) or ""
                    if c.get("t") == "s" and v.isdigit() and int(v) < len(shared):
                        v = shared[int(v)]
                    cells.append(v)
                if any(cells):
                    rows.append("\t".join(cells))
            sheets.append("\n".join(rows))
        return "\f".join(sheets)

def html_text(h):
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(tr|p|div|li|h\d|td|th)>", lambda m: "\t" if m.group(0).lower() in ("</td>", "</th>") else "\n", h)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", h))
    lines = (" ".join(l.split()) for l in t.splitlines())
    return "\n".join(l for l in lines if l)

def _pdf(data):
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "d.pdf"; f.write_bytes(data)
        try:
            return subprocess.run([exe, "-layout", str(f), "-"], capture_output=True, text=True, timeout=120).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

def text(data, name=""):
    ext = Path(name).suffix.lower()
    try:
        if data[:5] == b"%PDF-" or ext == ".pdf":
            t = _pdf(data)
            if t is None:
                return "", "pdftotext missing"
            return (t[:MAX_CHARS], "pdf") if t.strip() else ("", "no text layer")
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                n = set(z.namelist())
            if "word/document.xml" in n:
                return _docx(data)[:MAX_CHARS], "docx"
            if "xl/workbook.xml" in n:
                return _xlsx(data)[:MAX_CHARS], "xlsx"
            if "ppt/presentation.xml" in n:
                return _pptx(data)[:MAX_CHARS], "pptx"
            return "", "unsupported"
        s = data.decode("utf-8", "replace")
        if ext in (".htm", ".html") or re.match(r"\s*<(!doctype|html)", s[:200], re.I):
            return html_text(s)[:MAX_CHARS], "html"
        if ext in (".csv", ".tsv"):
            return s[:MAX_CHARS], "csv"
        if ext in (".txt", ".md", "") and "\x00" not in s[:4000]:
            return s[:MAX_CHARS], "text"
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError):
        return "", "unreadable"
    return "", "unsupported"

def page_of(text, pos):
    return text.count("\f", 0, pos) + 1
