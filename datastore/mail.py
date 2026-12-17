"""Read an email saved as a file: .eml (the standard internet message, as Thunderbird, Apple Mail, Gmail's "Download message" and most
programs save it) or .msg (Outlook's own format). Standard library only.

    parse(data, name) -> {"headers": {from, to, cc, bcc, date, subject, message_id}, "body": text, "body_kind": plain|html|rtf|"",
                          "attachments": [{"name", "data", "type"}], "skipped": [(name, why)], "warnings": [...]}
    text(data, name)  -> (the message as searchable text: headers, attachment list, body; "email" or a reason it could not be read)

Attachments are returned as files. A message attached to the message comes back as its own .eml (an Outlook message inside a .msg is turned
into one), so the dropbox files it, and its attachments, like any other email. Small pictures shown in the body (logos, signature icons) are
listed as skipped, not returned; larger ones (a pasted screenshot) are attachments like any other.

The .msg reader: a .msg is a Compound File (the container older Office files use), read here by a small reader of that format (CompoundFile),
and its properties by number (MS-OXMSG). Bodies kept only as compressed RTF are decompressed (MS-OXRTFCP) and the RTF reduced to plain text.
"""
import datetime, email, email.policy, email.utils, mimetypes, re, struct
from email.message import EmailMessage
from pathlib import Path

SMALL_INLINE = 15 * 1024          # a picture in the body smaller than this is a logo or icon, not evidence
MAX_ATTACHMENTS = 500

class MailError(ValueError):
    pass

def is_mail(name):
    return Path(str(name)).suffix.lower() in (".eml", ".msg")

# ---------------------------------------------------------------------------------------------------------------- .eml

def _addr(v):
    return " ".join(str(v or "").split())

def _date(v):
    try:
        d = email.utils.parsedate_to_datetime(str(v))
        return d.isoformat() if d else str(v or "")
    except (TypeError, ValueError, IndexError):
        return str(v or "")

def _guess_name(n, ctype):
    return f"attachment-{n}{mimetypes.guess_extension(ctype or '') or '.bin'}"

def _parse_eml(data):
    msg = email.message_from_bytes(data, policy=email.policy.default)
    if not any(msg.get(h) for h in ("From", "To", "Subject", "Date", "Message-ID")):
        raise MailError("no message headers (From, To, Subject, Date) at the start of the file")
    head = {k: _addr(msg.get(h, "")) for k, h in (("from", "From"), ("to", "To"), ("cc", "Cc"), ("bcc", "Bcc"), ("subject", "Subject"), ("message_id", "Message-ID"))}
    head["date"] = _date(msg.get("Date", ""))
    plain, html, atts, skipped, warnings = None, None, [], [], []

    def content(part):
        try:
            return part.get_content()
        except (LookupError, ValueError, AssertionError) as e:              # unknown charset or broken transfer encoding: keep the raw bytes
            warnings.append(f"part {part.get_content_type()} not decoded cleanly ({e})")
            raw = part.get_payload(decode=True) or b""
            return raw.decode("utf-8", "replace") if part.get_content_maintype() == "text" else raw

    def walk(part):
        nonlocal plain, html
        ctype = part.get_content_type()
        name = part.get_filename()
        disp = part.get_content_disposition()
        if ctype == "message/rfc822":                                         # a message attached to the message: filed as its own .eml
            inner = part.get_payload()
            inner = inner[0] if isinstance(inner, list) and inner else inner
            body = inner.as_bytes() if hasattr(inner, "as_bytes") else (part.get_payload(decode=True) or b"")
            subj = inner.get("Subject", "") if hasattr(inner, "get") else ""
            atts.append({"name": name or f"{(_safe_stem(subj) or 'attached message')}.eml", "data": body, "type": ctype})
            return
        if part.is_multipart():
            for sub in part.iter_parts():
                walk(sub)
            return
        if not name and disp != "attachment" and ctype in ("text/plain", "text/html"):
            if ctype == "text/plain" and plain is None:
                plain = content(part); return
            if ctype == "text/html" and html is None:
                html = content(part); return
        data = part.get_payload(decode=True) or b""
        if not data:
            skipped.append((name or ctype, "empty")); return
        if part.get_content_maintype() == "image" and disp != "attachment" and part.get("Content-ID") and len(data) < SMALL_INLINE:
            skipped.append((name or ctype, "a small picture in the message body (a logo or signature icon)")); return
        atts.append({"name": name or _guess_name(len(atts) + 1, ctype), "data": data, "type": ctype})

    walk(msg)
    if plain is not None and str(plain).strip():
        body, kind = str(plain), "plain"
    elif html is not None:
        from datastore import doctext
        body, kind = doctext.html_text(str(html)), "html"
    else:
        body, kind = "", ""
    return head, body, kind, atts, skipped, warnings

def _safe_stem(s):
    return re.sub(r"[^\w.\- ]+", "_", str(s or "")).strip(". _")[:80]

# ---------------------------------------------------------------------------------------------------------------- Compound File (.msg container)

ENDOFCHAIN, FREESECT = 0xFFFFFFFE, 0xFFFFFFFF
CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

class CompoundFile:
    """Just enough of the Compound File Binary format to read streams by path: the FAT, the mini stream and the directory tree."""
    def __init__(self, data):
        if data[:8] != CFB_MAGIC:
            raise MailError("not an Outlook .msg file (no Compound File signature)")
        self.d = data
        self.ss = 1 << struct.unpack_from("<H", data, 0x1E)[0]
        self.mss = 1 << struct.unpack_from("<H", data, 0x20)[0]
        n_fat, first_dir = struct.unpack_from("<II", data, 0x2C)
        self.cutoff, first_minifat, n_minifat, first_difat, n_difat = struct.unpack_from("<IIIII", data, 0x38)
        if self.ss not in (512, 4096) or self.mss != 64:
            raise MailError("damaged .msg file (unexpected sector size)")
        difat = [x for x in struct.unpack_from("<109I", data, 0x4C) if x not in (FREESECT, ENDOFCHAIN)]
        s, seen = first_difat, set()
        while s not in (ENDOFCHAIN, FREESECT) and n_difat and s not in seen:
            seen.add(s)
            vals = struct.unpack_from(f"<{self.ss // 4}I", data, self._off(s))
            difat += [x for x in vals[:-1] if x not in (FREESECT, ENDOFCHAIN)]
            s = vals[-1]
        self.fat = []
        for s in difat[:n_fat]:
            self.fat += struct.unpack_from(f"<{self.ss // 4}I", data, self._off(s))
        self.minifat = []
        if n_minifat:
            raw = self._chain(first_minifat)
            self.minifat = list(struct.unpack_from(f"<{len(raw) // 4}I", raw))
        dirs = self._chain(first_dir)
        self.entries = []
        for i in range(len(dirs) // 128):
            e = dirs[i * 128:(i + 1) * 128]
            nlen = struct.unpack_from("<H", e, 64)[0]
            left, right, child = struct.unpack_from("<III", e, 68)
            start, size = struct.unpack_from("<IQ", e, 116)
            if self.ss == 512:
                size &= 0xFFFFFFFF
            self.entries.append({"name": e[:max(0, nlen - 2)].decode("utf-16-le", "replace"), "type": e[66], "left": left, "right": right,
                                 "child": child, "start": start, "size": size})
        if not self.entries or self.entries[0]["type"] != 5:
            raise MailError("damaged .msg file (no root entry)")
        root = self.entries[0]
        self.ministream = self._chain(root["start"])[:root["size"]] if root["size"] else b""

    def _off(self, s):
        o = (s + 1) * self.ss
        if o >= len(self.d):                                                  # a short last sector is tolerated, a sector past the end is not
            raise MailError("damaged .msg file (sector past the end)")
        return o

    def _chain(self, s, table=None, size=None, mini=False):
        out, seen = [], set()
        table = self.fat if table is None else table
        while s not in (ENDOFCHAIN, FREESECT):
            if s in seen or s >= len(table):
                raise MailError("damaged .msg file (broken sector chain)")
            seen.add(s)
            if mini:
                out.append(self.ministream[s * self.mss:(s + 1) * self.mss])
            else:
                o = self._off(s); out.append(self.d[o:o + self.ss])
            s = table[s]
        b = b"".join(out)
        return b if size is None else b[:size]

    def children(self, idx):
        """{name: entry index} of a storage's direct children (walks the sibling tree)."""
        out, stack, seen = {}, [self.entries[idx]["child"]], set()
        while stack:
            i = stack.pop()
            if i == FREESECT or i in seen or i >= len(self.entries):
                continue
            seen.add(i)
            e = self.entries[i]
            out[e["name"]] = i
            stack += [e["left"], e["right"]]
        return out

    def read(self, idx):
        e = self.entries[idx]
        if e["size"] < self.cutoff:
            return self._chain(e["start"], self.minifat, e["size"], mini=True)
        return self._chain(e["start"], size=e["size"])

# ---------------------------------------------------------------------------------------------------------------- .msg properties

class _Props:
    """The properties of one message, recipient or attachment storage: fixed-size ones from __properties_version1.0, the rest from __substg1.0_ streams."""
    def __init__(self, cf, idx, header):
        self.cf, self.idx = cf, idx
        self.kids = cf.children(idx)
        self.fixed = {}
        p = self.kids.get("__properties_version1.0")
        if p is not None:
            raw = cf.read(p)
            for o in range(header, len(raw) - 15, 16):
                tag, _flags = struct.unpack_from("<II", raw, o)
                self.fixed[tag] = raw[o + 8:o + 16]

    def get(self, pid, binary=False):
        for t in ((0x0102,) if binary else (0x001F, 0x001E, 0x0102)):
            i = self.kids.get(f"__substg1.0_{pid:04X}{t:04X}")
            if i is not None and self.cf.entries[i]["type"] == 2:
                raw = self.cf.read(i)
                if binary or t == 0x0102:
                    return raw
                return (raw.decode("utf-16-le", "replace") if t == 0x001F else raw.decode("cp1252", "replace")).rstrip("\x00")
        return None

    def int(self, pid):
        v = self.fixed.get((pid << 16) | 0x0003)
        return struct.unpack("<i", v[:4])[0] if v else None

    def time(self, pid):
        v = self.fixed.get((pid << 16) | 0x0040)
        if not v:
            return ""
        ticks = struct.unpack("<Q", v)[0]
        if not ticks:
            return ""
        return (datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(microseconds=ticks // 10)).isoformat()

    def storage(self, name):
        i = self.kids.get(name)
        return i if i is not None and self.cf.entries[i]["type"] == 1 else None

def _lzfu(data):
    """Decompress Outlook's compressed RTF (MS-OXRTFCP)."""
    if len(data) < 16:
        return b""
    _csize, rsize, magic, _crc = struct.unpack_from("<IIII", data, 0)
    if magic == 0x414C454D:                                                    # "MELA": stored uncompressed
        return data[16:16 + rsize]
    if magic != 0x75465A4C:                                                    # "LZFu"
        return b""
    prebuf = (b"{\\rtf1\\ansi\\mac\\deff0\\deftab720{\\fonttbl;}{\\f0\\fnil \\froman \\fswiss \\fmodern \\fscript \\fdecor MS Sans SerifSymbolArialTimes New RomanCourier"
              b"{\\colortbl\\red0\\green0\\blue0\r\n\\par \\pard\\plain\\f0\\fs20\\b\\i\\u\\tab\\tx")
    buf = bytearray(4096); buf[:len(prebuf)] = prebuf
    w, out, i = len(prebuf), bytearray(), 16
    while i < len(data) and len(out) < rsize:
        flags = data[i]; i += 1
        for bit in range(8):
            if i >= len(data) or len(out) >= rsize:
                break
            if flags & (1 << bit):
                if i + 1 >= len(data):
                    break
                ref = (data[i] << 8) | data[i + 1]; i += 2
                off, ln = ref >> 4, (ref & 0xF) + 2
                if off == w:
                    return bytes(out)
                for k in range(ln):
                    c = buf[(off + k) % 4096]
                    out.append(c); buf[w] = c; w = (w + 1) % 4096
            else:
                c = data[i]; i += 1
                out.append(c); buf[w] = c; w = (w + 1) % 4096
    return bytes(out[:rsize])

def rtf_text(rtf):
    """Plain text from RTF: an HTML body wrapped in RTF (\\fromhtml) is unwrapped and read as HTML; otherwise control words and groups are dropped."""
    s = rtf.decode("latin-1", "replace") if isinstance(rtf, bytes) else str(rtf)
    if "\\fromhtml" in s:
        parts = re.findall(r"\{\\\*\\htmltag\d*\s?((?:[^{}\\]|\\[{}\\]|\\'[0-9a-fA-F]{2}|\\par\b ?|\\tab\b ?)*)\}|\\htmlrtf0 ?((?:[^{}\\]|\\'[0-9a-fA-F]{2}|\\par\b ?|\\tab\b ?|\\[{}\\])*)", s)
        html = "".join(a or b for a, b in parts)
        html = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", "replace"), html)
        html = html.replace("\\par", "\n").replace("\\tab", "\t").replace("\\{", "{").replace("\\}", "}").replace("\\\\", "\\")
        from datastore import doctext
        return doctext.html_text(html)
    out, depth, skip_at, i = [], 0, None, 0
    while i < len(s):
        c = s[i]
        if c == "{":
            depth += 1
            if skip_at is None and (s.startswith("{\\*", i) or re.match(r"\{\\(fonttbl|colortbl|stylesheet|info|pict|header|footer)\b", s[i:i + 14])):
                skip_at = depth
            i += 1
        elif c == "}":
            if skip_at == depth:
                skip_at = None
            depth -= 1; i += 1
        elif c == "\\":
            m = re.match(r"\\([a-z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)", s[i:i + 40])
            if not m:
                i += 1; continue
            i += len(m.group(0))
            if skip_at is not None:
                continue
            word, hexv, sym = m.group(1), m.group(3), m.group(4)
            if hexv:
                out.append(bytes([int(hexv, 16)]).decode("cp1252", "replace"))
            elif word in ("par", "line"):
                out.append("\n")
            elif word == "tab":
                out.append("\t")
            elif word == "u" and m.group(2):
                out.append(chr(int(m.group(2)) % 65536))
                if i < len(s) and s[i] == "?":
                    i += 1
            elif sym and sym in "{}\\":
                out.append(sym)
        else:
            if skip_at is None and c not in "\r\n":
                out.append(c)
            i += 1
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()

R_TYPES = {1: "to", 2: "cc", 3: "bcc"}

def _msg_message(cf, idx, header):
    """(headers, body, kind, attachments, skipped, warnings) for the message stored at entry idx."""
    p = _Props(cf, idx, header)
    warnings = []
    to, cc, bcc = [], [], []
    for name, i in sorted(p.kids.items()):
        if name.startswith("__recip_version1.0_"):
            r = _Props(cf, i, 8)
            disp, addr = r.get(0x3001) or "", r.get(0x39FE) or r.get(0x3003) or ""
            who = f"{disp} <{addr}>" if disp and addr and addr not in disp else (disp or addr)
            {"to": to, "cc": cc, "bcc": bcc}[R_TYPES.get(r.int(0x0C15) or 1, "to")].append(who)
    sender = p.get(0x0C1A) or ""
    s_addr = p.get(0x5D01) or p.get(0x0C1F) or p.get(0x0065) or ""
    head = {"from": f"{sender} <{s_addr}>" if sender and s_addr and s_addr not in sender else (sender or s_addr),
            "to": "; ".join(to) or (p.get(0x0E04) or ""), "cc": "; ".join(cc) or (p.get(0x0E03) or ""), "bcc": "; ".join(bcc) or (p.get(0x0E02) or ""),
            "subject": p.get(0x0037) or "", "message_id": p.get(0x1035) or "",
            "date": p.time(0x0039) or p.time(0x0E06) or ""}
    transport = p.get(0x007D) or ""
    if transport and not head["date"]:
        m = re.search(r"^Date:\s*(.+)$", transport, re.M)
        head["date"] = _date(m.group(1).strip()) if m else ""
    body, kind = p.get(0x1000), "plain"
    if not (body or "").strip():
        html = p.get(0x1013, binary=True)
        if html:
            from datastore import doctext
            cp = p.int(0x3FDE)
            enc = {65001: "utf-8", 1252: "cp1252", 28591: "latin-1"}.get(cp or 0, "utf-8")
            body, kind = doctext.html_text(html.decode(enc, "replace")), "html"
        else:
            rtf = p.get(0x1009, binary=True)
            body, kind = (rtf_text(_lzfu(rtf)), "rtf") if rtf else ("", "")
    atts, skipped = [], []
    for name, i in sorted(p.kids.items()):
        if not name.startswith("__attach_version1.0_"):
            continue
        a = _Props(cf, i, 8)
        fname = a.get(0x3707) or a.get(0x3704) or a.get(0x3001) or ""
        mime = a.get(0x370E) or ""
        sub = a.storage("__substg1.0_3701000D")
        if sub is not None:                                                     # an Outlook message attached to this one: rebuilt as an .eml
            try:
                inner = _as_eml(*_msg_message(cf, sub, 24)[:4])
            except MailError as e:
                skipped.append((fname or "attached message", f"not read: {e}")); continue
            atts.append({"name": f"{_safe_stem(Path(fname).stem if fname else inner['Subject'] or 'attached message')}.eml", "data": inner.as_bytes(), "type": "message/rfc822"})
            continue
        data = a.get(0x3701, binary=True)
        if not data:
            skipped.append((fname or "attachment", "no file data (a link, or an object Outlook keeps elsewhere)")); continue
        cid = a.get(0x3712)
        if cid and mime.startswith("image/") and len(data) < SMALL_INLINE:
            skipped.append((fname or mime, "a small picture in the message body (a logo or signature icon)")); continue
        atts.append({"name": fname or _guess_name(len(atts) + 1, mime), "data": data, "type": mime or mimetypes.guess_type(fname)[0] or "application/octet-stream"})
    return head, body or "", kind if body else "", atts, skipped, warnings

def _as_eml(head, body, kind, atts):
    m = EmailMessage()
    for k, h in (("from", "From"), ("to", "To"), ("cc", "Cc"), ("subject", "Subject"), ("message_id", "Message-ID")):
        if head.get(k):
            m[h] = " ".join(head[k].replace("\r", " ").replace("\n", " ").split())
    if head.get("date"):
        try:
            m["Date"] = email.utils.format_datetime(datetime.datetime.fromisoformat(head["date"]))
        except ValueError:
            m["Date"] = head["date"]
    m.set_content(body or "")
    for a in atts:
        mt, _, st = (a["type"] or "application/octet-stream").partition("/")
        if mt == "message":
            m.add_attachment(a["data"], maintype="application", subtype="octet-stream", filename=a["name"])
        else:
            m.add_attachment(a["data"], maintype=mt or "application", subtype=st or "octet-stream", filename=a["name"])
    return m

def _parse_msg(data):
    cf = CompoundFile(data)
    head, body, kind, atts, skipped, warnings = _msg_message(cf, 0, 32)
    if not any(head.values()) and not body:
        raise MailError("no message properties found (a Compound File, but not an Outlook message)")
    return head, body, kind, atts, skipped, warnings

# ---------------------------------------------------------------------------------------------------------------- both

def parse(data, name=""):
    if data[:8] == CFB_MAGIC or Path(name).suffix.lower() == ".msg":
        head, body, kind, atts, skipped, warnings = _parse_msg(data)
    else:
        head, body, kind, atts, skipped, warnings = _parse_eml(data)
    if len(atts) > MAX_ATTACHMENTS:
        skipped += [(a["name"], f"more than {MAX_ATTACHMENTS} attachments") for a in atts[MAX_ATTACHMENTS:]]
        atts = atts[:MAX_ATTACHMENTS]
    return {"headers": head, "body": body.replace("\r\n", "\n").strip(), "body_kind": kind, "attachments": atts, "skipped": skipped, "warnings": warnings}

def _size(n):
    return f"{n:,} bytes" if n < 1024 else f"{n / 1024:,.0f} KB" if n < 1024 * 1024 else f"{n / 1048576:,.1f} MB"

def as_text(m):
    h = m["headers"]
    lines = [f"{label}: {h[k]}" for k, label in (("from", "From"), ("to", "To"), ("cc", "Cc"), ("bcc", "Bcc"), ("date", "Date"), ("subject", "Subject"), ("message_id", "Message-ID")) if h.get(k)]
    if m["attachments"]:
        lines.append("Attachments: " + "; ".join(f"{a['name']} ({_size(len(a['data']))})" for a in m["attachments"]))
    if m["skipped"]:
        lines.append("Not kept: " + "; ".join(f"{n} ({why})" for n, why in m["skipped"][:30]))
    lines += ["", m["body"] or "(no message text)"]
    return "\n".join(lines)

def text(data, name=""):
    try:
        return as_text(parse(data, name)), "email"
    except (MailError, struct.error, IndexError, ValueError) as e:
        return "", f"unreadable: {e}"
