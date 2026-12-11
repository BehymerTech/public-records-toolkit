"""Local users and login sessions. Standard library only.

Kept in their own file, <case>/datastore/auth.db, so password hashes never travel with case.db (exports, shares, backups of the case data).
Login is switched on by the first account: while there are no users the app is open, as before. Passwords are hashed with scrypt and a per-user salt;
a session is a random token kept only as its SHA-256 hash. Roles: admin (manages users), investigator (reads and writes), viewer (reads only).
`google_sub` is reserved for a later "Sign in with Google" (the account is matched by the verified Google ID, never by e-mail text alone)."""
import hashlib, hmac, os, re, secrets, sqlite3, time
from pathlib import Path

ROLES = ("admin", "investigator", "viewer")
NAME = re.compile(r"^[a-z][a-z0-9._-]{1,31}$")
SESSION_DAYS = 30
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  username    TEXT PRIMARY KEY,
  display     TEXT NOT NULL DEFAULT '',
  role        TEXT NOT NULL DEFAULT 'investigator',
  pw_hash     TEXT NOT NULL DEFAULT '',
  email       TEXT NOT NULL DEFAULT '',
  google_sub  TEXT NOT NULL DEFAULT '',
  disabled    INTEGER NOT NULL DEFAULT 0,
  created     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash  TEXT PRIMARY KEY,
  username    TEXT NOT NULL REFERENCES users(username),
  created     INTEGER NOT NULL,
  expires     INTEGER NOT NULL
);
"""
_FAILS = {}                                                     # username -> (count, first_time): a short lockout against guessing

def path(case_dir):
    return Path(case_dir) / "datastore" / "auth.db"

def connect(case_dir):
    p = path(case_dir); p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p); con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con

def _hash(password, salt=None):
    salt = salt or os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return salt.hex() + "$" + h.hex()

def _check(password, stored):
    try:
        salt, h = stored.split("$")
        return hmac.compare_digest(_hash(password, bytes.fromhex(salt)).split("$")[1], h)
    except ValueError:
        return False

def count(case_dir):
    if not path(case_dir).exists():
        return 0
    con = connect(case_dir)
    try:
        return con.execute("SELECT COUNT(*) FROM users WHERE disabled=0").fetchone()[0]
    finally:
        con.close()

def create(case_dir, username, password, display="", role="investigator", email=""):
    username = (username or "").strip().lower()
    if not NAME.match(username):
        raise ValueError("username: 2-32 characters, lowercase letters, digits, . _ -, starting with a letter")
    if role not in ROLES:
        raise ValueError("role must be admin, investigator or viewer")
    if len(password or "") < 10:
        raise ValueError("password: at least 10 characters")
    con = connect(case_dir)
    try:
        if con.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise ValueError("that username is taken")
        con.execute("INSERT INTO users(username,display,role,pw_hash,email,created) VALUES (?,?,?,?,?,?)",
                    (username, (display or username)[:60], role, _hash(password), email[:120], time.strftime("%Y-%m-%d")))
        con.commit()
    finally:
        con.close()
    return username

def login(case_dir, username, password):
    """A session token for a good username and password, else None. Five bad tries in ten minutes lock the name for that long."""
    username = (username or "").strip().lower()
    n, t0 = _FAILS.get(username, (0, 0))
    if n >= 5 and time.time() - t0 < 600:
        raise PermissionError("too many attempts; try again in a few minutes")
    con = connect(case_dir)
    try:
        r = con.execute("SELECT pw_hash, disabled FROM users WHERE username=?", (username,)).fetchone()
        ok = _check(password or "", r["pw_hash"] if r else _hash("x")) and r is not None and not r["disabled"] and r["pw_hash"] != ""
        if not ok:
            _FAILS[username] = (n + 1, t0 if n and time.time() - t0 < 600 else time.time())
            return None
        _FAILS.pop(username, None)
        tok = secrets.token_urlsafe(32); now = int(time.time())
        con.execute("DELETE FROM sessions WHERE expires<?", (now,))
        con.execute("INSERT INTO sessions(token_hash,username,created,expires) VALUES (?,?,?,?)", (hashlib.sha256(tok.encode()).hexdigest(), username, now, now + SESSION_DAYS * 86400))
        con.commit()
        return tok
    finally:
        con.close()

def from_token(case_dir, token):
    """The user dict for a live session token, else None."""
    if not token or not path(case_dir).exists():
        return None
    con = connect(case_dir)
    try:
        r = con.execute("""SELECT u.username, u.display, u.role, u.email FROM sessions s JOIN users u ON u.username=s.username
                           WHERE s.token_hash=? AND s.expires>? AND u.disabled=0""", (hashlib.sha256(token.encode()).hexdigest(), int(time.time()))).fetchone()
        return dict(r) if r else None
    finally:
        con.close()

def logout(case_dir, token):
    con = connect(case_dir)
    try:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256((token or "").encode()).hexdigest(),)); con.commit()
    finally:
        con.close()

def listing(case_dir):
    con = connect(case_dir)
    try:
        return [dict(r) for r in con.execute("SELECT username, display, role, email, disabled, created, (google_sub!='') AS google FROM users ORDER BY username")]
    finally:
        con.close()

def update(case_dir, username, role=None, display=None, disabled=None, password=None):
    con = connect(case_dir)
    try:
        if con.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone() is None:
            raise KeyError(username)
        if role is not None:
            if role not in ROLES: raise ValueError("role must be admin, investigator or viewer")
            con.execute("UPDATE users SET role=? WHERE username=?", (role, username))
        if display is not None:
            con.execute("UPDATE users SET display=? WHERE username=?", (display[:60], username))
        if disabled is not None:
            con.execute("UPDATE users SET disabled=? WHERE username=?", (int(bool(disabled)), username))
            if disabled: con.execute("DELETE FROM sessions WHERE username=?", (username,))
        if password is not None:
            if len(password) < 10: raise ValueError("password: at least 10 characters")
            con.execute("UPDATE users SET pw_hash=? WHERE username=?", (_hash(password), username))
            con.execute("DELETE FROM sessions WHERE username=?", (username,))
        left = con.execute("SELECT COUNT(*) FROM users WHERE disabled=0 AND role='admin'").fetchone()[0]
        if left == 0:
            raise ValueError("at least one active admin is required")
        con.commit()
    finally:
        con.close()
