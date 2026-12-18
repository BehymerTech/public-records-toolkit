"""Images in comments, with their text read by OCR. Standard library only (tesseract, if installed, does the reading).

A screenshot of a text message or a photo of a page is often the tip itself. An image comment keeps the image in the case folder
(<case>/comments/images/<hash>.<ext>, never outside it) and its text, read by OCR, in comments.image_alt. That text is the image's alt
text on screen, is shown under the image (camera icon), can be corrected by a person, and is found by the case's search.
Images are accepted only by their bytes (JPEG, PNG, GIF, WebP; see photos.sniff), up to photos.MAX_BYTES. OCR is deterministic code,
not the AI pass. Without tesseract the image is still kept and the comment says the text was not read.
"""
import hashlib, re, shutil, subprocess
from pathlib import Path
from . import photos, store

MAX_ALT = 20000                 # characters of OCR text kept per image
FOLDER = "comments/images"
NO_TOOL, NO_TEXT, READ, EDITED = "no OCR tool", "no text found", "read by OCR", "corrected by hand"

def clean(text):
    """OCR output as readable lines: trailing spaces gone, runs of blank lines folded to one, capped."""
    lines = [l.rstrip() for l in (text or "").replace("\r", "").replace("\f", "\n").split("\n")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return out[:MAX_ALT]

def ocr(path):
    """The text in an image, or None when tesseract is not installed or fails."""
    exe = shutil.which("tesseract")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, str(path), "-"], capture_output=True, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return None
    return clean(p.stdout.decode("utf-8", "replace")) if p.returncode == 0 else None

def add(con, case_dir, target_type, target_id, data, caption="", author="", read=None):
    """Store an image as a new comment on a record and read its text. Returns (comment_id, ocr_status). Raises ValueError. The caller
    checks the target exists and commits. The same image twice shares one file."""
    if not data:
        raise ValueError("no image was sent")
    if len(data) > photos.MAX_BYTES:
        raise ValueError(f"the image is larger than {photos.MAX_BYTES // 1048576} MB")
    mime = photos.sniff(data)
    if mime is None:
        raise ValueError("that is not a JPEG, PNG, GIF or WebP image")
    sha = hashlib.sha256(data).hexdigest()
    rel = f"{FOLDER}/{sha[:24]}.{photos.KINDS[mime]}"
    path = Path(case_dir) / rel
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    text = (read or ocr)(path)
    text = None if text is None else clean(text)
    status = NO_TOOL if text is None else (READ if text else NO_TEXT)
    cid = store.new_id()
    con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,image_path,image_mime,image_alt,image_ocr) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (cid, target_type, target_id, (caption or "").strip()[:8000], author, store.today(), rel, mime, text or "", status))
    return cid, status

def set_text(con, comment_id, text):
    """A person corrects the text read from the image. Returns False when there is no such image comment."""
    return con.execute("UPDATE comments SET image_alt=?, image_ocr=?, updated=? WHERE id=? AND image_path!=''",
                       (clean(text), EDITED, store.today(), comment_id)).rowcount == 1

def file_of(con, case_dir, comment_id):
    """(path, mime) of a comment's image, only if it is inside the case folder; else None."""
    r = con.execute("SELECT image_path, image_mime FROM comments WHERE id=? AND image_path!=''", (comment_id,)).fetchone()
    if r is None:
        return None
    root = Path(case_dir).resolve()
    p = (root / r[0]).resolve()
    return (p, r[1]) if root in p.parents and p.is_file() else None

def forget(con, case_dir, rel):
    """After a comment is deleted: remove its image file when no other comment uses it."""
    if not rel or con.execute("SELECT 1 FROM comments WHERE image_path=?", (rel,)).fetchone():
        return
    root = Path(case_dir).resolve()
    p = (root / rel).resolve()
    if root in p.parents and p.is_file():
        p.unlink()

def search(con, words, limit=20):
    """Comments whose text or image text holds every word (case ignored). Newest first."""
    words = [w for w in words if w][:8]
    if not words:
        return []
    cond = " AND ".join(["(body || ' ' || COALESCE(image_alt,'')) LIKE ? ESCAPE '\\'"] * len(words))
    args = ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in words]
    rows = con.execute(f"SELECT id, target_type, target_id, body, image_alt, image_path, author, created FROM comments WHERE {cond} ORDER BY created DESC, rowid DESC LIMIT ?", args + [limit]).fetchall()
    out = []
    for r in rows:
        r = dict(r) if hasattr(r, "keys") else dict(zip(("id", "target_type", "target_id", "body", "image_alt", "image_path", "author", "created"), r))
        text = (r["body"] + "\n" + (r["image_alt"] or "")).strip()
        low, at = text.lower(), text.lower().find(words[0].lower())
        start = max(0, at - 80)
        out.append({"id": r["id"], "target_type": r["target_type"], "target_id": r["target_id"], "author": r["author"], "created": r["created"],
                    "image": bool(r["image_path"]), "in_image": bool(r["image_alt"]) and all(w.lower() in r["image_alt"].lower() for w in words),
                    "snip": ("… " if start else "") + re.sub(r"\s+", " ", text[start:start + 240]) + (" …" if start + 240 < len(text) else "")})
    return out
