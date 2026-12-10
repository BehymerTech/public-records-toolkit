"""Non-JSON responses for API functions (kept out of server.py so API modules can import it safely)."""

class Raw:
    """Return Raw(bytes, content_type, headers) from an API function to send bytes as-is."""
    def __init__(self, data, ctype="application/octet-stream", headers=None):
        self.data, self.ctype, self.headers = data, ctype, headers or {}
