"""The signed-in person for the request being handled (set by the server, read by API modules). Thread-local: the server handles each request on its own thread."""
import threading
_t = threading.local()

def set(user):
    _t.user = user

def user():
    """{'username','display','role'} or None (no login set up, or a background job)."""
    return getattr(_t, "user", None)

def name(default=""):
    u = user()
    return u["username"] if u else default

def set_token(t):
    _t.token = t

def token():
    return getattr(_t, "token", "")

def set_secure(on):
    _t.secure = bool(on)

def secure():
    """True when the request came in over HTTPS."""
    return getattr(_t, "secure", False)
