"""Build small Outlook .msg files for tests: a Compound File writer (FAT, mini stream, directory) and the MS-OXMSG property layout.
Only what the reader needs; every name and address in a test is invented."""
import struct

ENDOFCHAIN, FREESECT, FATSECT = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD
SS, MSS, CUTOFF = 512, 64, 4096

def _pad(b, n):
    return b + b"\x00" * (-len(b) % n)

def compound(tree):
    """tree: {name: bytes (a stream) or dict (a storage)} under the root. Returns the file's bytes."""
    entries = [{"name": "Root Entry", "type": 5, "kids": [], "data": None}]
    def add(d, parent):
        for name, v in d.items():
            e = {"name": name, "type": 1 if isinstance(v, dict) else 2, "kids": [], "data": None if isinstance(v, dict) else v}
            entries.append(e); entries[parent]["kids"].append(len(entries) - 1)
            if isinstance(v, dict):
                add(v, len(entries) - 1)
    add(tree, 0)
    sectors, fat = [], []
    def put(data):                                     # consecutive sectors, chained; returns the first sector
        if not data:
            return ENDOFCHAIN
        data = _pad(data, SS)
        first = len(sectors)
        n = len(data) // SS
        for i in range(n):
            sectors.append(data[i * SS:(i + 1) * SS])
            fat.append(first + i + 1 if i < n - 1 else ENDOFCHAIN)
        return first
    mini, minifat = b"", []
    for e in entries[1:]:
        if e["type"] != 2:
            e["start"], e["size"] = ENDOFCHAIN, 0
            continue
        d = e["data"]
        e["size"] = len(d)
        if len(d) < CUTOFF:
            if not d:
                e["start"] = ENDOFCHAIN; continue
            first = len(mini) // MSS
            blk = _pad(d, MSS)
            n = len(blk) // MSS
            minifat += [first + i + 1 if i < n - 1 else ENDOFCHAIN for i in range(n)]
            mini += blk
            e["start"] = first
        else:
            e["start"] = put(d)
    root = entries[0]
    root["start"], root["size"] = put(mini), len(mini)
    mf_start = put(b"".join(struct.pack("<I", x) for x in minifat)) if minifat else ENDOFCHAIN
    for e in entries:                                  # siblings as a chain to the right; the tree need not be balanced for a reader
        kids = e["kids"]
        e["child"] = kids[0] if kids else FREESECT
        for a, b in zip(kids, kids[1:] + [None]):
            entries[a]["right"] = b if b is not None else FREESECT
    dirs = b""
    for e in entries:
        nm = (e["name"] + "\x00").encode("utf-16-le")
        rec = nm.ljust(64, b"\x00") + struct.pack("<HBB", len(nm), e["type"], 1)
        rec += struct.pack("<III", FREESECT, e.get("right", FREESECT), e["child"]) + b"\x00" * 16 + b"\x00" * 4 + b"\x00" * 16
        rec += struct.pack("<IQ", e["start"], e["size"])
        dirs += rec
    dir_start = put(_pad(dirs, SS))
    n_fat = 1
    while n_fat * (SS // 4) < len(sectors) + n_fat:
        n_fat += 1
    fat_ids = list(range(len(sectors), len(sectors) + n_fat))
    fat += [FATSECT] * n_fat
    fat += [FREESECT] * (n_fat * (SS // 4) - len(fat))
    fat_bytes = b"".join(struct.pack("<I", x) for x in fat)
    for i in range(n_fat):
        sectors.append(fat_bytes[i * SS:(i + 1) * SS])
    assert n_fat <= 109
    hdr = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\x00" * 6
    hdr += struct.pack("<IIIIIIIII", 0, n_fat, dir_start, 0, CUTOFF, mf_start, -(-len(minifat) * 4 // SS), ENDOFCHAIN, 0)
    hdr += b"".join(struct.pack("<I", x) for x in fat_ids + [FREESECT] * (109 - n_fat))
    assert len(hdr) == 512
    return hdr + b"".join(sectors)

def _u(s):
    return s.encode("utf-16-le")

def _props(header, fixed):
    """__properties_version1.0: a header of `header` bytes, then 16-byte entries (tag, flags, 8-byte value)."""
    return b"\x00" * header + b"".join(struct.pack("<II", tag, 6) + val.ljust(8, b"\x00") for tag, val in fixed)

def filetime(iso):
    import datetime
    d = datetime.datetime.fromisoformat(iso)
    return struct.pack("<Q", int((d - datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)).total_seconds() * 10_000_000))

def lzfu_literal(rtf):
    """Outlook's compressed RTF, written with literals only (valid, just not smaller)."""
    out = bytearray()
    for i in range(0, len(rtf), 8):
        out.append(0); out += rtf[i:i + 8]
    return struct.pack("<IIII", len(out) + 12, len(rtf), 0x75465A4C, 0) + bytes(out)

def message(subject="", sender=("", ""), to=(), cc=(), body=None, html=None, rtf=None, date=None, attachments=(), header=32):
    """One message storage's children. attachments: dicts {name, data, mime, cid} or {name, message: {...message kwargs}}."""
    d = {}
    if subject: d["__substg1.0_0037001F"] = _u(subject)
    if sender[0]: d["__substg1.0_0C1A001F"] = _u(sender[0])
    if sender[1]: d["__substg1.0_5D01001F"] = _u(sender[1])
    if body is not None: d["__substg1.0_1000001F"] = _u(body)
    if html is not None: d["__substg1.0_10130102"] = html.encode("utf-8")
    if rtf is not None: d["__substg1.0_10090102"] = lzfu_literal(rtf.encode("latin-1"))
    fixed = [((0x0039 << 16) | 0x0040, filetime(date))] if date else []
    if html is not None:
        fixed.append(((0x3FDE << 16) | 0x0003, struct.pack("<i", 65001)))
    d["__properties_version1.0"] = _props(header, fixed)
    for i, (who, kind) in enumerate([(w, 1) for w in to] + [(w, 2) for w in cc]):
        d[f"__recip_version1.0_#{i:08X}"] = {"__substg1.0_3001001F": _u(who[0]), "__substg1.0_39FE001F": _u(who[1]),
                                              "__properties_version1.0": _props(8, [((0x0C15 << 16) | 0x0003, struct.pack("<i", kind))])}
    for i, a in enumerate(attachments):
        st = {"__substg1.0_3707001F": _u(a["name"]), "__properties_version1.0": _props(8, [])}
        if "message" in a:
            st["__substg1.0_3701000D"] = message(header=24, **a["message"])
        else:
            st["__substg1.0_37010102"] = a["data"]
            if a.get("mime"): st["__substg1.0_370E001F"] = _u(a["mime"])
            if a.get("cid"): st["__substg1.0_3712001F"] = _u(a["cid"])
        d[f"__attach_version1.0_#{i:08X}"] = st
    return d

def build(**kw):
    return compound(message(**kw))
