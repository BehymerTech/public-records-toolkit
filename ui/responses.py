"""Non-JSON responses for API functions (kept out of server.py so API modules can import it safely)."""
import re
from pathlib import Path

# Audio and video a browser can play in an <audio> or <video> element, with the type to send. Served by RawFile, so a player can seek.
MEDIA_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".ogg": "audio/ogg", ".oga": "audio/ogg",
               ".opus": "audio/ogg", ".flac": "audio/flac", ".weba": "audio/webm",
               ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".ogv": "video/ogg"}

class Raw:
    """Return Raw(bytes, content_type, headers) from an API function to send bytes as-is."""
    def __init__(self, data, ctype="application/octet-stream", headers=None):
        self.data, self.ctype, self.headers = data, ctype, headers or {}

class RawFile:
    """Return RawFile(path, content_type, headers) to send a file from disk in pieces instead of reading it into memory. The server honours a
    browser's Range request (206 Partial Content), which audio and video players need to seek and to start without loading the whole file."""
    def __init__(self, path, ctype="application/octet-stream", headers=None):
        self.path, self.ctype, self.headers = Path(path), ctype, headers or {}

_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")

def byte_range(header, size):
    """The (start, end) bytes, end included, asked for by a Range header with a single range; None to send the whole file (no header, several
    ranges, or one the server does not read); "bad" when the range lies outside the file (answered with 416)."""
    m = _RANGE.match((header or "").strip())
    if not m or not (m.group(1) or m.group(2)):
        return None
    a, b = m.groups()
    if a == "":                                   # bytes=-N: the last N bytes
        n = int(b)
        if n == 0:
            return "bad"
        return max(0, size - n), size - 1
    start, end = int(a), (int(b) if b else size - 1)
    if start >= size or end < start:
        return "bad"
    return start, min(end, size - 1)
