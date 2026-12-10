"""Photos attached to entities. Standard library only.

The file is copied into <case>/photos/<entity>/<hash>.<ext>; entity_photos records whose it is, a caption and where it came from. A photo is
accepted only if its first bytes say it is a JPEG, PNG, GIF or WebP (never trust a file name or a declared type), and only up to MAX_BYTES.
SVG is refused: it can carry script. The same file on the same entity is stored once.
"""
import hashlib
from pathlib import Path
from . import store

MAX_BYTES = 12 * 1024 * 1024
KINDS = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}

def sniff(data):
    """The image type from the bytes themselves, or None."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None

def add(con, case_dir, entity_id, data, caption="", source=""):
    """Store a photo for an entity. Returns (photo_id, created). Raises ValueError / LookupError. The caller commits."""
    if con.execute("SELECT 1 FROM entities WHERE id=?", (entity_id,)).fetchone() is None:
        raise LookupError("no such entity")
    if not data:
        raise ValueError("no image was sent")
    if len(data) > MAX_BYTES:
        raise ValueError(f"the image is larger than {MAX_BYTES // 1048576} MB")
    mime = sniff(data)
    if mime is None:
        raise ValueError("that is not a JPEG, PNG, GIF or WebP image")
    sha = hashlib.sha256(data).hexdigest()
    r = con.execute("SELECT id FROM entity_photos WHERE entity_id=? AND sha256=?", (entity_id, sha)).fetchone()
    if r:
        return r[0], False
    rel = f"photos/{entity_id}/{sha[:20]}.{KINDS[mime]}"
    path = Path(case_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    first = con.execute("SELECT 1 FROM entity_photos WHERE entity_id=?", (entity_id,)).fetchone() is None
    pid = store.new_id()
    con.execute("INSERT INTO entity_photos(id,entity_id,path,mime,sha256,size_bytes,caption,source,is_primary,added) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (pid, entity_id, rel, mime, sha, len(data), caption[:300], source[:300], int(first), store.today()))
    con.execute("UPDATE entities SET updated=? WHERE id=?", (store.today(), entity_id))
    return pid, True

def set_primary(con, photo_id):
    r = con.execute("SELECT entity_id FROM entity_photos WHERE id=?", (photo_id,)).fetchone()
    if r is None:
        raise LookupError("no such photo")
    con.execute("UPDATE entity_photos SET is_primary=0 WHERE entity_id=?", (r[0],))
    con.execute("UPDATE entity_photos SET is_primary=1 WHERE id=?", (photo_id,))

def update(con, photo_id, caption=None, source=None):
    if con.execute("SELECT 1 FROM entity_photos WHERE id=?", (photo_id,)).fetchone() is None:
        raise LookupError("no such photo")
    if caption is not None:
        con.execute("UPDATE entity_photos SET caption=? WHERE id=?", (caption[:300], photo_id))
    if source is not None:
        con.execute("UPDATE entity_photos SET source=? WHERE id=?", (source[:300], photo_id))

def remove(con, case_dir, photo_id):
    """Delete the record and the file (nothing else points at it). If it was the main photo, another becomes the main one."""
    r = con.execute("SELECT entity_id, path, is_primary FROM entity_photos WHERE id=?", (photo_id,)).fetchone()
    if r is None:
        raise LookupError("no such photo")
    con.execute("DELETE FROM entity_photos WHERE id=?", (photo_id,))
    root = Path(case_dir).resolve()
    p = (root / r[1]).resolve()
    if root in p.parents and p.is_file():
        p.unlink()
    if r[2]:
        nxt = con.execute("SELECT id FROM entity_photos WHERE entity_id=? ORDER BY added, id LIMIT 1", (r[0],)).fetchone()
        if nxt:
            con.execute("UPDATE entity_photos SET is_primary=1 WHERE id=?", (nxt[0],))

def of_entities(con, ids):
    """{entity_id: [photo dicts]} with the main photo first."""
    out = {i: [] for i in ids}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        cur = con.execute(f"SELECT id, entity_id, caption, source, is_primary, mime, size_bytes, added FROM entity_photos WHERE entity_id IN ({','.join('?' * len(part))}) ORDER BY is_primary DESC, added, id", part)
        for pid, eid, cap, src, prim, mime, size, added in cur:
            out[eid].append({"id": pid, "caption": cap, "source": src, "primary": bool(prim), "mime": mime, "size": size, "added": added})
    return out
