"""Plain text out of a downloaded document, for searching. Standard library only, plus pdftotext (poppler) for PDFs when it is installed.

text(data, name) -> (text, mode): mode says how the text was got ("pdf", "docx", "xlsx", "pptx", "odt", "ods", "odp", "csv", "html", "text",
or "<format> via LibreOffice") or why there is none ("no text layer" for a scanned PDF, which the OCR tool can read later; "pdftotext missing";
"libreoffice missing"; "unsupported"). PDF pages, spreadsheet sheets and slides are separated by a form feed (\\f), so a page number is the
count of form feeds before a match plus one.
Office files: Word, Excel and PowerPoint (2007 and later, including macro-enabled and template variants) and OpenDocument (LibreOffice,
OpenOffice) are read with the standard library. Older binary formats (.doc, .xls, .ppt), RTF, WordPerfect, Works and Apple iWork files are
converted first by LibreOffice (soffice --headless, with its own throwaway profile, so it works while LibreOffice is open), when it is installed.
Emails saved as .eml or Outlook .msg files are read by datastore/mail.py (mode "email": headers, attachment list and message text)."""
import html as _html, io, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_CHARS = 2_900_000                     # under ingest.TEXT_CAP (bytes), so the text is kept in the database

def _xml_text(xml, para_tags, tabs=True):
    out, cur = [], []
    for el in ET.fromstring(xml).iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "t" and el.text:
            cur.append(el.text)
        elif tag == "tab" and tabs:                   # Word's <w:tab/> is a tab; PowerPoint's <a:tab> only defines a tab stop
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
        return "\f".join(_xml_text(z.read(s), {"p"}, tabs=False) for s in slides)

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

ODF = {"application/vnd.oasis.opendocument.text": "odt", "application/vnd.oasis.opendocument.text-template": "odt",
       "application/vnd.oasis.opendocument.spreadsheet": "ods", "application/vnd.oasis.opendocument.spreadsheet-template": "ods",
       "application/vnd.oasis.opendocument.presentation": "odp", "application/vnd.oasis.opendocument.presentation-template": "odp"}
LEGACY = {".doc": "docx", ".dot": "docx", ".rtf": "docx", ".wpd": "docx", ".wps": "docx", ".pages": "docx", ".sxw": "odt",
          ".xls": "xlsx", ".xlt": "xlsx", ".xlsb": "xlsx", ".wk1": "xlsx", ".wks": "xlsx", ".numbers": "xlsx", ".sxc": "ods",
          ".ppt": "pptx", ".pot": "pptx", ".pps": "pptx", ".key": "pptx", ".sxi": "odp"}
OFFICE = {".docx", ".docm", ".dotx", ".dotm", ".xlsx", ".xlsm", ".xltx", ".xltm", ".pptx", ".pptm", ".potx", ".ppsx",
          ".odt", ".ott", ".ods", ".ots", ".odp", ".otp", *LEGACY}

def _odf(data, kind):
    """Text of an OpenDocument file: paragraphs and headings in order; a spreadsheet's rows tab-separated, one sheet per page; one slide per page."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ET.fromstring(z.read("content.xml"))
    tag = lambda el: el.tag.rsplit("}", 1)[-1]
    def inner(el):
        out = [el.text or ""]
        for c in el:
            t = tag(c)
            out.append("\t" if t == "tab" else "\n" if t == "line-break" else " " * int(c.get("{urn:oasis:names:tc:opendocument:xmlns:text:1.0}c", "1")) if t == "s" else inner(c))
            out.append(c.tail or "")
        return "".join(out)
    if kind == "ods":
        sheets = []
        for tb in (e for e in root.iter() if tag(e) == "table"):
            rows = []
            for row in (r for r in tb.iter() if tag(r) == "table-row"):
                cells = []
                for c in row:
                    if tag(c) not in ("table-cell", "covered-table-cell"):
                        continue
                    v = "\n".join(inner(p) for p in c if tag(p) in ("p", "h"))
                    rep = min(int(c.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-columns-repeated", "1")), 50)
                    cells += [v] * (rep if v else 1)
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    rows.append("\t".join(cells))
            sheets.append("\n".join(rows))
        return "\f".join(sheets)
    if kind == "odp":
        pages = [e for e in root.iter() if tag(e) == "page"]
        return "\f".join("\n".join(inner(p) for p in pg.iter() if tag(p) in ("p", "h")) for pg in pages)
    return "\n".join(inner(p) for p in root.iter() if tag(p) in ("p", "h"))

def soffice():
    return shutil.which("soffice") or shutil.which("libreoffice") or ""

def _convert(data, ext, target):
    """Bytes of the file converted by LibreOffice to `target` (docx, xlsx, pptx, odt...), or None when LibreOffice is missing or fails."""
    exe = soffice()
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / ("in" + ext); src.write_bytes(data)
        out = Path(td) / "out"
        try:
            subprocess.run([exe, f"-env:UserInstallation=file://{td}/profile", "--headless", "--norestore", "--convert-to", target, "--outdir", str(out), str(src)],
                           capture_output=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            return b""
        got = list(out.glob("*")) if out.is_dir() else []
        return got[0].read_bytes() if got else b""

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
        if ext in (".eml", ".msg"):
            from datastore import mail
            t, mode = mail.text(data, name)
            return t[:MAX_CHARS], mode
        if data[:5] == b"%PDF-" or ext == ".pdf":
            t = _pdf(data)
            if t is None:
                return "", "pdftotext missing"
            return (t[:MAX_CHARS], "pdf") if t.strip() else ("", "no text layer")
        if ext in LEGACY:                                         # older binary formats, RTF, iWork: LibreOffice converts, then the reader below
            conv = _convert(data, ext, LEGACY[ext])
            if conv is None:
                return "", "libreoffice missing"
            if not conv:
                return "", "unreadable"
            t, mode = text(conv, "converted." + LEGACY[ext])
            return t, (mode + " via LibreOffice") if t else mode
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                n = set(z.namelist())
                mime = z.read("mimetype").decode("ascii", "replace").strip() if "mimetype" in n else ""
            if mime in ODF:
                return _odf(data, ODF[mime])[:MAX_CHARS], ODF[mime]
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
