"""The case synopsis: what the case is about, who it is about and where it stops, written by the investigator in Markdown on the Dashboard.

It is given to the AI pass with its tasks (aiqueue.context) as direction: what to look for first and what to leave alone. It is never evidence, and it is not part
of a share or a packet. Every saved version is kept."""
import datetime, re

TEMPLATE = "# Summary\n\n\n# Primary Investigation Targets\n\n\n# Scope\n\n"
LIMIT = 20000

class Conflict(Exception):
    """Someone saved a newer version since this one was opened."""

def current(con):
    """{"version", "body", "author", "at"}; version 0 with the starting sections when nothing has been written."""
    r = con.execute("SELECT id, body, author, at FROM case_synopsis ORDER BY id DESC LIMIT 1").fetchone()
    return dict(zip(("version", "body", "author", "at"), r)) if r else {"version": 0, "body": TEMPLATE, "author": "", "at": ""}

def history(con, limit=50):
    return [dict(zip(("version", "body", "author", "at"), r)) for r in con.execute("SELECT id, body, author, at FROM case_synopsis ORDER BY id DESC LIMIT ?", (limit,))]

def written(body):
    """The text without its empty sections, '' when nothing but headings is there."""
    parts = re.split(r"(?m)^(?=#{1,6}\s)", body or "")
    return "\n\n".join(p.strip() for p in parts if re.sub(r"(?m)\A#{1,6}\s.*$", "", p).strip())

def save(con, body, version, author=""):
    """Store a new version. `version` is the one the writer started from; Conflict when it is no longer the current one. The caller commits."""
    if not isinstance(body, str):
        raise ValueError("the synopsis is text")
    body = body.replace("\r\n", "\n").strip() + "\n"
    if len(body) > LIMIT:
        raise ValueError(f"the synopsis is too long ({len(body):,} characters; at most {LIMIT:,}): it goes with every AI pass, so keep it to what directs the work")
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")                       # read and write as one step, so two people saving at once cannot both win
    now = current(con)
    if version != now["version"]:
        raise Conflict(f"{now['author'] or 'someone'} saved a newer version ({now['at']}) while you were writing")
    if body.strip() != now["body"].strip():
        con.execute("INSERT INTO case_synopsis(body,author,at) VALUES (?,?,?)", (body if body.strip() else TEMPLATE, author or "", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
    return current(con)
