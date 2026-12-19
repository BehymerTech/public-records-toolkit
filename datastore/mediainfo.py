"""What a recording is: its length, when it was made, and a title that says so. Deterministic; uses ffprobe when it is installed.

A dropped audio or video file is transcribed by the dropbox (connectors/tools/pdf-ocr, datastore/speech.py). This module names the evidence item:
    Audio recording, Mar. 11, 2026, 7:28 a.m. (32:52): Voice 260311_072805
The start time comes from the file name when the recorder wrote one there (phones and voice recorders do: 260311_072805, 20260311_072805,
2026-03-11 07.28.05), read as the device's local time, with the UTC offset the file's metadata gives when it has one. The file's own
`creation_time` is reported beside it: on many phones it is when the recording was finished, so start plus length should come close to it,
and the summary says whether it does. Without a time in the name, the metadata time is given as the time the file was made. Nothing is
guessed beyond that: no time, no date in the title."""
import datetime as dt, json, re, shutil, subprocess
from pathlib import Path

from .newstitle import show_date

MEDIA = {".mp3", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".flac", ".aac", ".wma", ".amr", ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg", ".3gp"}
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg", ".3gp"}
NAME_TIMES = [re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})(?!\d)"),                  # 260311_072805 (yymmdd_hhmmss)
              re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})(?!\d)"),                  # 20260311_072805
              re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})[ _T](\d{2})[.:-]?(\d{2})[.:-]?(\d{2})(?!\d)")]    # 2026-03-11 07.28.05
COPY = re.compile(r"\s*(\(\d{1,3}\)|_\d{1,3}_|-\s?copy|\s?copy)$", re.I)                                   # "name (2)", "name _2_" (a renamed copy)
AGREE = dt.timedelta(minutes=5)


def stamp(sec):
    sec = int(round(sec or 0))
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def probe(path):
    """{duration (s), created (aware UTC datetime), offset (timedelta), video (bool)} from ffprobe; {} when ffprobe is missing or fails."""
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    try:
        p = subprocess.run([exe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)], capture_output=True, text=True, timeout=60)
        j = json.loads(p.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    f = j.get("format") or {}
    tags = {k.lower(): v for k, v in (f.get("tags") or {}).items()}
    out = {"video": any(s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic") for s in j.get("streams") or [])}
    try:
        out["duration"] = float(f["duration"])
    except (KeyError, TypeError, ValueError):
        pass
    ct = tags.get("creation_time") or tags.get("date")
    if ct:
        try:
            out["created"] = dt.datetime.fromisoformat(ct.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
        except ValueError:
            pass
    off = tags.get("com.samsung.android.utc_offset") or tags.get("utc_offset") or ""
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", off.strip())
    if m:
        out["offset"] = (1 if m.group(1) == "+" else -1) * dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return out


def from_name(stem):
    """The local date and time a recorder wrote in the file name, as a naive datetime, or None."""
    for i, rx in enumerate(NAME_TIMES):
        m = rx.search(stem)
        if not m:
            continue
        y, mo, d, h, mi, s = (int(x) for x in m.groups())
        if i == 0:
            y += 2000
        try:
            t = dt.datetime(y, mo, d, h, mi, s)
        except ValueError:
            continue
        if 1990 <= t.year <= dt.date.today().year + 1:
            return t
    return None


def clock(t):
    h = t.hour % 12 or 12
    return f"{h}:{t.minute:02d} " + ("a.m." if t.hour < 12 else "p.m.")


def offset_text(off):
    mins = int(off.total_seconds() // 60)
    return f"UTC{'+' if mins >= 0 else '-'}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"


def describe(path, name=None):
    """{"title", "lines" (Markdown lines for the summary), "recorded" (ISO start, local, or ''), "duration"} for a recording."""
    path = Path(path)
    name = name or path.name
    stem = COPY.sub("", Path(name).stem).strip() or Path(name).stem
    info = probe(path)
    kind = "Video recording" if info.get("video") or (not info and path.suffix.lower() in VIDEO_EXT) else "Audio recording"
    dur = info.get("duration")
    start = from_name(stem)
    created, off = info.get("created"), info.get("offset")
    bits, when = [], ""
    if dur:
        bits.append(f"{stamp(dur)} long")
    if start:
        when = f"{show_date(start.date().isoformat())}, {clock(start)}"
        zone = f" (device time, {offset_text(off)})" if off is not None else " (device time)"
        bits.append(f"started {when}{zone}, from the file name")
        if created:
            if off is not None and dur:
                end = start - off + dt.timedelta(seconds=dur)                         # the name's start in UTC, plus the length
                gap = abs(end.replace(tzinfo=dt.timezone.utc) - created)
                verdict = "which agrees with the start and length" if gap <= AGREE else f"which is {stamp(gap.total_seconds())} away from start plus length: check which is right"
            else:
                verdict = "(compare it with the start and length)"
            bits.append(f"the file's metadata says it was written {created.strftime('%Y-%m-%d %H:%M')} UTC, {verdict}")
    elif created:
        local = created + off if off is not None else created
        when = f"{show_date(local.date().isoformat())}, {clock(local)}"
        bits.append(f"file written {when} ({offset_text(off) if off is not None else 'UTC'}) per its metadata; on many phones that is when the recording ended")
    title = f"{kind}, {when} ({stamp(dur)}): {stem}" if when and dur else f"{kind}, {when}: {stem}" if when else f"{kind} ({stamp(dur)}): {stem}" if dur else f"{kind}: {stem}"
    lines = [f"**Recording:** {'; '.join(bits)}." if bits else "**Recording:** length and date not read (ffprobe is not installed, or the file has no metadata)."]
    return {"title": title[:200], "lines": lines, "recorded": start.isoformat() if start else "", "duration": dur or 0}


def retitle(con, case_dir, ev_id, actor=""):
    """Title an existing recording item with describe(), add its Recording line to the summary, and log the change. Returns the new title or ''.
    The caller commits."""
    r = con.execute("SELECT title, type, content_md FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if not r or r[1] != "recording":
        return ""
    old, _, md = r
    orig = con.execute("SELECT path FROM evidence_files WHERE ev_id=? AND role='original' ORDER BY path LIMIT 1", (ev_id,)).fetchone()
    if not orig:
        return ""
    p = Path(case_dir) / orig[0]
    if not p.exists() or p.suffix.lower() not in MEDIA:
        return ""
    d = describe(p)
    if d["title"] == old:
        return ""
    md = md or ""
    first, _, rest = md.partition("\n") if md.startswith("# ") else ("", "", md)
    if "**Recording:**" not in rest:
        rest = rest.replace("**Text extraction:**", "\n".join(d["lines"]) + "\n\n**Text extraction:**", 1) if "**Text extraction:**" in rest else rest + "\n" + "\n".join(d["lines"]) + "\n"
    md = f"# {d['title']}\n" + (f"Earlier title: {first[2:]}\n" if first[2:] and first[2:] != d["title"] else "") + rest
    con.execute("UPDATE evidence SET title=?, content_md=?, updated=datetime('now') WHERE ev_id=?", (d["title"], md, ev_id))
    from . import ingest
    ingest.add_event(con, ev_id, "retitled", old=old, new=d["title"], rule="recording title (datastore/mediainfo.py)", by=actor or "")
    return d["title"]
