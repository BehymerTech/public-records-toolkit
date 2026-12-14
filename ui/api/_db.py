"""Shared datastore access for API modules (leading underscore: not loaded as an API)."""
import sqlite3

def path(ctx):
    return ctx.case_dir / "datastore" / "case.db"

def ro(ctx):
    """Read-only connection, or None if the case has no datastore yet."""
    p = path(ctx)
    if not p.exists():
        return None
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con

BUSY_SECONDS = 30          # how long a write waits for another writer (a connector run, the AI sweep) before giving up; SQLite's own default is 5

def rw(ctx):
    con = sqlite3.connect(path(ctx), timeout=BUSY_SECONDS)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def like(term):
    """Escape a user search term for LIKE ... ESCAPE '\\'."""
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

def intval(s, default, lo, hi):
    try:
        return max(lo, min(hi, int(s)))
    except (TypeError, ValueError):
        return default


def order_by(q, columns, default, tiebreak):
    """Build an ORDER BY clause from ?sort=<key>&dir=asc|desc. `columns` maps allowed keys to SQL expressions, so
    nothing from the request ever reaches the SQL text. Unknown keys fall back to `default` (a full clause)."""
    expr = columns.get((q or {}).get("sort"))
    if expr is None:
        return "ORDER BY " + default
    direction = "DESC" if (q or {}).get("dir") == "desc" else "ASC"
    return f"ORDER BY ({expr}) IS NULL, {expr} {direction}, {tiebreak}"
