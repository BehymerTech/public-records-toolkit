#!/usr/bin/env python3
"""Text extraction step. stdin: {"file", "work_dir", "dpi"?}; stdout: a short JSON summary (the text itself is written under work_dir/text/).
For a PDF: each page's text layer is read with pdftotext; a page with almost no text (a scan) is rendered with pdftoppm and read with
tesseract. For an image: tesseract. Plain text and Markdown are passed through. Needs the poppler tools and tesseract for scans; without
tesseract, scanned pages are reported as unread instead of failing the file. Audio and video are transcribed on this machine
(datastore/speech.py: faster-whisper, with ffmpeg); without it the file is filed with a warning and no text. Office documents, spreadsheets and
presentations (Word, Excel, PowerPoint, OpenDocument, RTF and older binary formats) are read by datastore/doctext.py, with LibreOffice converting
the older formats; each sheet or slide is a page. Emails (.eml, Outlook .msg) are read by datastore/mail.py: headers, the list of attachments and
the message text (the attachments are filed as their own items by the dropbox). Standard library only."""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

STAMP = re.compile(r"^\s*DOC ID\s*-*>?\s*\d+\s*$", re.M | re.I)     # the Secretary of State prints this on every page of a scanned filing; it is not content
def body_chars(t):
    return len(STAMP.sub("", t).strip())

MIN_CHARS = 25                       # a page with fewer characters than this is treated as a scan
IMAGES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
OFFICE = {".docx", ".docm", ".dotx", ".dotm", ".xlsx", ".xlsm", ".xltx", ".xltm", ".pptx", ".pptm", ".potx", ".ppsx", ".odt", ".ott", ".ods", ".ots", ".odp", ".otp",
          ".doc", ".dot", ".rtf", ".wpd", ".wps", ".pages", ".sxw", ".xls", ".xlt", ".xlsb", ".wk1", ".wks", ".numbers", ".sxc", ".ppt", ".pot", ".pps", ".key", ".sxi"}   # as datastore/doctext.OFFICE
MEDIA = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".flac", ".aac", ".wma", ".amr", ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg", ".3gp"}   # as datastore/speech.MEDIA

def run(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, timeout=timeout)

def page_count(pdf):
    out = run(["pdfinfo", str(pdf)]).stdout.decode("utf-8", "replace")
    m = re.search(r"^Pages:\s+(\d+)", out, re.M)
    return int(m.group(1)) if m else 0

def layer_text(pdf, n):
    r = run(["pdftotext", "-layout", "-f", str(n), "-l", str(n), str(pdf), "-"])
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""

def ocr_image(img, ocr_cmd="tesseract"):
    r = run([ocr_cmd, str(img), "stdout"], timeout=600)
    text = r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
    if len(text.strip()) < 20:                               # a small screenshot: tesseract reads little below ~20 px letters, so try once more enlarged
        big = enlarged(img)
        if big:
            try:
                r = run([ocr_cmd, str(big), "stdout"], timeout=600)
                if r.returncode == 0 and len(r.stdout.strip()) > len(text.strip()):
                    text = r.stdout.decode("utf-8", "replace")
            finally:
                big.unlink(missing_ok=True)
    return text

def enlarged(img, factor=3, max_side=1600):
    """A grey copy of a small image scaled up `factor` times (a temporary PNG beside nothing the case keeps), or None when the image is already
    large or Pillow is not installed (it is optional: without it small screenshots are read as they are)."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    try:
        with Image.open(img) as im:
            if max(im.size) >= max_side:
                return None
            g = ImageOps.grayscale(im).resize((im.width * factor, im.height * factor), Image.LANCZOS)
            fd, out = tempfile.mkstemp(suffix=".png"); os.close(fd)
            g.save(out)
            return Path(out)
    except (OSError, ValueError):
        return None

def ocr_page(pdf, n, dpi, tmp):
    stem = Path(tmp) / f"p{n}"
    run(["pdftoppm", "-r", str(dpi), "-f", str(n), "-l", str(n), "-png", str(pdf), str(stem)])
    imgs = sorted(Path(tmp).glob(f"p{n}-*.png"))
    text = ocr_image(imgs[0]) if imgs else ""
    for i in imgs:
        i.unlink()
    return text

def wacz_pages(path, warnings):
    """One text per captured page, headed by its address, title and capture time. Reads only pages/pages.jsonl (the archive itself, which can be gigabytes, is not opened)."""
    import zipfile
    out = []
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise SystemExit("this does not look like a WACZ file (not a zip archive)")
    with z:
        names = [n for n in z.namelist() if n.endswith("pages.jsonl")]
        if not names:
            raise SystemExit("this WACZ has no pages/pages.jsonl, so there is no page list to read")
        empty = 0
        for n in sorted(names):
            for line in z.read(n).decode("utf-8", "replace").splitlines():
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or not d.get("url"):
                    continue
                text = re.sub(r"\n{3,}", "\n\n", str(d.get("text") or "")).strip()[:200000]
                empty += not text
                out.append(f"URL: {d['url']}\nTitle: {d.get('title', '')}\nCaptured: {d.get('ts', '')}\n\n{text}")
    if not out:
        raise SystemExit("this WACZ lists no pages")
    if empty:
        warnings.append(f"{empty} of {len(out)} captured page(s) have no recorded text (record with page text on, or use the HTML saved from the page)")
    return out

def extract(path, dpi=200, have_ocr=None):
    """(list of page texts, list of methods per page, warnings). Methods: text, ocr, unread."""
    have_ocr = shutil.which("tesseract") is not None if have_ocr is None else have_ocr
    suffix = path.suffix.lower()
    warnings = []
    with open(path, "rb") as f:                                   # a PDF or image saved without its extension (some portals do this) is read as what it is
        head = f.read(8)
    real = next((e for m, e in ((b"%PDF-", ".pdf"), (b"\x89PNG", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF8", ".gif"), (b"II*\x00", ".tif"), (b"MM\x00*", ".tif")) if head.startswith(m)), "")
    if real and suffix != real and not (real == ".jpg" and suffix == ".jpeg") and not (real == ".tif" and suffix == ".tiff"):
        suffix = real
    if suffix in (".txt", ".md", ".csv", ".tsv", ".json"):
        return [path.read_text(encoding="utf-8", errors="replace")], ["text"], warnings
    if suffix in (".html", ".htm"):                               # a saved web page: the visible text, without scripts and styles
        from html.parser import HTMLParser
        class Plain(HTMLParser):
            def __init__(self):
                super().__init__(); self.out, self.skip = [], 0
            def handle_starttag(self, tag, attrs):
                self.skip += tag in ("script", "style", "noscript")
                if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table"):
                    self.out.append("\n")
                elif tag in ("td", "th"):
                    self.out.append(" | ")
            def handle_endtag(self, tag):
                self.skip -= (tag in ("script", "style", "noscript")) and self.skip > 0
            def handle_data(self, d):
                if not self.skip:
                    self.out.append(d)
        pl = Plain(); pl.feed(path.read_text(encoding="utf-8", errors="replace"))
        import re as _re
        return [_re.sub(r"\n\s*\n+", "\n\n", _re.sub(r"[ \t]+", " ", "".join(pl.out))).strip()], ["text"], warnings
    if suffix == ".wacz":                                         # a web capture (ArchiveWeb.page, Browsertrix): the text the browser rendered, page by page
        return wacz_pages(path, warnings), None, warnings
    if suffix in (".eml", ".msg"):                                # an email: headers, attachment list and message text
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from datastore import mail
        try:
            m = mail.parse(path.read_bytes(), path.name)
        except (mail.MailError, ValueError, IndexError, __import__("struct").error) as e:
            return [""], ["unread"], [f"the email could not be read ({e})"]
        return [mail.as_text(m)], ["text"], warnings + m["warnings"]
    if suffix in OFFICE:                                          # an office file: Word, Excel, PowerPoint, OpenDocument, RTF, older binary formats
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from datastore import doctext
        text, mode = doctext.text(path.read_bytes(), path.name)
        if not text.strip():
            why = {"libreoffice missing": f"LibreOffice is not installed, so this older {suffix} file was not read (see the README, Optional setup)",
                   "unreadable": "the file could not be read (damaged, password-protected, or not really this format)"}.get(mode, f"no text found ({mode})")
            return [""], ["unread"], [why]
        pages = text.split("\f")
        return pages, ["text"] * len(pages), warnings + ([f"read as {mode}"] if "LibreOffice" in mode else [])
    if suffix in MEDIA:                                           # a recording: speech to text on this machine
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from datastore import speech
        try:
            r = speech.transcribe(path)
        except speech.SpeechError as e:
            return [""], ["unread"], [f"not transcribed: {e}"]
        return [speech.as_text(r, path.name)], ["transcribed"], warnings + [f"{len(r['segments'])} passages over {speech.stamp(r['duration'])}"]
    if suffix in IMAGES:
        if not have_ocr:
            return [""], ["unread"], ["tesseract is not installed, so this image was not read"]
        return [ocr_image(path)], ["ocr"], warnings
    if suffix != ".pdf":
        raise SystemExit(f"cannot read a {suffix or 'file without an extension'} file")
    if not shutil.which("pdftotext"):
        raise SystemExit("pdftotext (poppler) is not installed")
    n = page_count(path)
    if n == 0:
        raise SystemExit("this does not look like a readable PDF (no pages)")
    pages, methods = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(1, n + 1):
            t = layer_text(path, i)
            if body_chars(t) >= MIN_CHARS:
                pages.append(t); methods.append("text")
            elif have_ocr:
                pages.append(ocr_page(path, i, dpi, tmp)); methods.append("ocr")
            else:
                pages.append(t); methods.append("unread")
    if "unread" in methods:
        warnings.append(f"{methods.count('unread')} scanned page(s) were not read because tesseract is not installed")
    return pages, methods, warnings

def main():
    a = json.load(sys.stdin)
    src, work = Path(a["file"]), Path(a["work_dir"])
    if not src.is_file():
        raise SystemExit(f"no such file: {src}")
    pages, methods, warnings = extract(src, int(a.get("dpi") or 200))
    methods = methods or ["text"] * len(pages)
    (work / "text").mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"\n\f--- page {i} ---\n{t}" if len(pages) > 1 else t for i, t in enumerate(pages, 1))
    out = work / "text" / (src.stem + ".txt")
    out.write_text(body, encoding="utf-8")
    summary = {"file": src.name, "pages": len(pages), "text_pages": methods.count("text"), "ocr_pages": methods.count("ocr"), "unread_pages": methods.count("unread"), "transcribed": methods.count("transcribed"),
               "characters": sum(len(t) for t in pages), "text_file": out.name, "warnings": warnings}
    (work / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary))

if __name__ == "__main__":
    main()
