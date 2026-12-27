"""Notifications: what happened in the case that a person wants to hear about, each person's own read marks and choices, and push to their devices.

scan() looks at the case itself (it does not rely on the work being done by the web server, because the AI pass and the tools run as their own processes):
  evidence   an evidence item was filed and its text matched against the case's people
  ai         the AI pass returned a task to Triage for review
  problem    a dropped file failed, the AI pass could not finish a task, or a saved login stopped working
Kept in <case>/datastore/notify.db, apart from case.db, because it holds the devices' push addresses and the server's push key. The first scan only
records what is already there, so an existing case does not announce its history. A notice on the site names the item; a PUSH never does: it can show on a
locked screen, so it carries counts only (push_text)."""
import datetime as dt, json, re, sqlite3, time
from pathlib import Path
from . import webpush

KINDS = {"evidence": "Evidence filed", "ai": "Back from the AI pass", "problem": "Problems"}
WHERE = ("push", "site", "off")                          # on the site and pushed; on the site only; neither
GROUP = (0, 5, 15, 60)                                   # minutes between pushes; 0 = as they happen
DEFAULTS = {"kinds": {k: "push" for k in KINDS}, "group_minutes": 15, "quiet": {"on": False, "start": "22:00", "end": "07:00"}}
SETTLE = 60                                              # seconds an evidence item rests before it is announced, so its facts are counted
KEEP_DAYS = 90
MAX_DEVICES = 10
APP = "Public Records Toolkit"
SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS seen (kind TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (kind, key));
CREATE TABLE IF NOT EXISTS reads (username TEXT NOT NULL, notice_id INTEGER NOT NULL, PRIMARY KEY (username, notice_id));
CREATE TABLE IF NOT EXISTS people (username TEXT PRIMARY KEY, prefs TEXT NOT NULL DEFAULT '{}', pushed_to INTEGER NOT NULL DEFAULT 0, pushed_at INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS devices (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL, last_ok INTEGER, last_error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

def path(case):
    return Path(case) / "datastore" / "notify.db"

def connect(case):
    p = path(case); new = not p.exists()
    con = sqlite3.connect(p, timeout=15); con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    if new:
        p.chmod(0o600)
    return con

# ---- what happened ----
def _plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"

def _utc(s):
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t.timestamp()                              # a time without a zone is this machine's own time
    except ValueError:
        return 0

def _query(db, sql, args=()):
    try:
        return db.execute(sql, args).fetchall()
    except sqlite3.OperationalError:                      # an older case without that table
        return []

def _evidence(db, now, busy):
    if busy:                                              # the dropbox is still working: its facts are not all recorded yet
        return
    for e in _query(db, "SELECT v.ev_id, MIN(v.at) AS at, e.title FROM evidence_events v JOIN evidence e ON e.ev_id=v.ev_id WHERE v.action='collected' GROUP BY v.ev_id ORDER BY v.ev_id"):
        if now - _utc(e["at"]) < SETTLE:
            continue
        ev = e["ev_id"]
        def detail(ev=ev, title=e["title"]):
            facts = sum(1 for r in _query(db, "SELECT source_evidence FROM facts WHERE source_evidence LIKE ?", (f"%{ev}%",)) if ev in re.split(r"[;,\s]+", r[0]))
            wait = _query(db, "SELECT COUNT(*) FROM ai_enrichments WHERE evidence=? AND status='proposed'", (ev,))
            n = wait[0][0] if wait else 0
            return f"{ev} filed: {_plural(facts, 'fact') if facts else 'no facts yet'}" + (f", {n} to review" if n else ""), title
        yield ev, detail, "#evidence/" + ev

def _ai(db, state):
    for a in _query(db, "SELECT id, ref, title, ai_at FROM actions WHERE review_state='needed' AND ai_state=? AND COALESCE(ai_at,'')<>'' AND status<>'complete' ORDER BY ai_at", (state,)):
        def detail(a=a):
            if state == "failed":
                return f"The AI pass could not finish {a['ref']}", a["title"]
            n = dict((r[0], r[1]) for r in _query(db, "SELECT status, COUNT(*) FROM ai_enrichments WHERE action_id=? GROUP BY status", (a["id"],)))
            got = [_plural(n["applied"], "change") + " recorded"] if n.get("applied") else []
            got += [f"{n['proposed']} to review"] if n.get("proposed") else []
            return f"{a['ref']} is back from the AI pass" + (": " + ", ".join(got) if got else ""), a["title"]
        yield f"{a['id']}|{a['ai_at']}", detail, "#triage/" + a["id"]

def _files(case):
    from runner import pipeline
    for e in pipeline.events(case, 500):
        if e.get("status") == "failed" and e.get("stage") == "*":
            yield (f"{e.get('ts')}|{e.get('file')}", lambda e=e: (f"The dropbox could not file {e.get('file')}", str(e.get("message") or e.get("error") or "")[:300]), "#workflows")

def _logins(case):
    from . import browsersvc
    try:
        rows = browsersvc.profiles(case)
    except (OSError, ValueError):
        return
    for p in rows:
        if p.get("works") is False:
            yield f"{p['name']}|{p.get('saved')}", lambda p=p: (f"The saved {p['name']} login no longer works", "Pages from that site are captured signed out until you sign in again."), "#workflows/browser"

def scan(case, now=None):
    """Record a notice for everything new since the last scan. Returns how many were added. The very first scan adds none."""
    from runner import pipeline
    now = now or time.time()
    dbp = Path(case) / "datastore" / "case.db"
    if not dbp.exists():
        return 0
    db = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True, timeout=15); db.row_factory = sqlite3.Row
    con = connect(case)
    try:
        first = con.execute("SELECT 1 FROM meta WHERE k='started'").fetchone() is None
        seen = {(r[0], r[1]) for r in con.execute("SELECT kind, key FROM seen")}
        added = 0
        sources = [("evidence", "evidence", _evidence(db, now + SETTLE if first else now, pipeline.PIPE_LOCK.locked() and not first)), ("ai", "ai", _ai(db, "done")),
                   ("problem", "ai-failed", _ai(db, "failed")), ("problem", "file", _files(case)), ("problem", "login", _logins(case))]
        for kind, src, rows in sources:
            for key, detail, link in rows:
                if (src, key) in seen:
                    continue
                if con.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (src, key)).rowcount and not first:
                    title, more = detail()
                    con.execute("INSERT INTO notices(at,kind,title,detail,link) VALUES (?,?,?,?,?)", (int(now), kind, title[:200], (more or "")[:400], link))
                    added += 1
        if first:
            con.execute("INSERT OR IGNORE INTO meta VALUES ('started',?)", (str(int(now)),))
        old = int(now) - KEEP_DAYS * 86400
        con.execute("DELETE FROM reads WHERE notice_id IN (SELECT id FROM notices WHERE at<?)", (old,)); con.execute("DELETE FROM notices WHERE at<?", (old,))
        con.commit()
        return added
    finally:
        con.close(); db.close()

# ---- one person's list and choices ----
def clean_prefs(p):
    """Stored or submitted choices with every field checked; anything unreadable falls back to the default. Submitted ones go through strict=... in set_prefs."""
    p = p if isinstance(p, dict) else {}
    kinds, q = p.get("kinds") if isinstance(p.get("kinds"), dict) else {}, p.get("quiet") if isinstance(p.get("quiet"), dict) else {}
    t = lambda v, d: v if isinstance(v, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v) else d
    return {"kinds": {k: kinds.get(k) if kinds.get(k) in WHERE else "push" for k in KINDS},
            "group_minutes": p.get("group_minutes") if p.get("group_minutes") in GROUP else DEFAULTS["group_minutes"],
            "quiet": {"on": q.get("on") is True, "start": t(q.get("start"), "22:00"), "end": t(q.get("end"), "07:00")}}

def prefs(con, user):
    r = con.execute("SELECT prefs FROM people WHERE username=?", (user,)).fetchone()
    return clean_prefs(json.loads(r[0]) if r else {})

def set_prefs(con, user, p):
    p = clean_prefs(p)
    con.execute("INSERT INTO people(username,prefs) VALUES (?,?) ON CONFLICT(username) DO UPDATE SET prefs=excluded.prefs", (user, json.dumps(p)))
    con.commit()
    return p

def _shown(p):
    on = [k for k, v in p["kinds"].items() if v != "off"]
    return on, ",".join("?" * len(on)) or "NULL"

def unread(con, user):
    on, marks = _shown(prefs(con, user))
    return con.execute(f"SELECT COUNT(*) FROM notices n WHERE kind IN ({marks}) AND NOT EXISTS (SELECT 1 FROM reads r WHERE r.username=? AND r.notice_id=n.id)", (*on, user)).fetchone()[0]

def listing(con, user, limit=50, before=0, only_unread=False):
    on, marks = _shown(prefs(con, user))
    rows = con.execute(f"""SELECT n.id, n.at, n.kind, n.title, n.detail, n.link, EXISTS (SELECT 1 FROM reads r WHERE r.username=? AND r.notice_id=n.id) AS read
        FROM notices n WHERE kind IN ({marks}) AND (?=0 OR n.id<?) {'AND NOT EXISTS (SELECT 1 FROM reads r WHERE r.username=? AND r.notice_id=n.id)' if only_unread else ''}
        ORDER BY n.id DESC LIMIT ?""", (user, *on, before, before, *([user] if only_unread else []), limit)).fetchall()
    return [{**dict(r), "read": bool(r["read"])} for r in rows]

def mark_read(con, user, ids=None, upto=None):
    """Mark these notices read for this person only; `upto` marks everything up to that notice (what the page showed, not what arrived since)."""
    if upto is not None:
        con.execute("INSERT OR IGNORE INTO reads SELECT ?, id FROM notices WHERE id<=?", (user, int(upto)))
    else:
        con.executemany("INSERT OR IGNORE INTO reads SELECT ?, id FROM notices WHERE id=?", [(user, int(i)) for i in ids or []])
    con.commit()

# ---- devices and push ----
def vapid_keys(con):
    r = dict(con.execute("SELECT k, v FROM meta WHERE k IN ('vapid_private','vapid_public')").fetchall())
    if len(r) != 2:
        con.execute("BEGIN IMMEDIATE")                    # two requests at once must not each make a key
        r = dict(con.execute("SELECT k, v FROM meta WHERE k IN ('vapid_private','vapid_public')").fetchall())
        if len(r) != 2:
            priv, pub = webpush.new_key()
            r = {"vapid_private": priv, "vapid_public": pub}
            con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", r.items())
        con.commit()
    return r["vapid_private"], r["vapid_public"]

def _latest(con):
    return con.execute("SELECT COALESCE(MAX(id),0) FROM notices").fetchone()[0]

def add_device(con, user, sub, label=""):
    """Remember a browser that agreed to push. The same browser registering again (or for another account) replaces its earlier entry."""
    keys = sub.get("keys") if isinstance(sub, dict) and isinstance(sub.get("keys"), dict) else {}
    ep = str(sub.get("endpoint") or "") if isinstance(sub, dict) else ""
    if not webpush.endpoint_ok(ep):
        raise ValueError("that is not an address of a known push service (Apple, Google, Mozilla or Microsoft)")
    webpush.check_keys(keys.get("p256dh"), keys.get("auth"))
    had = con.execute("SELECT endpoint FROM devices WHERE username=?", (user,)).fetchall()
    if len([r for r in had if r[0] != ep]) >= MAX_DEVICES:
        raise ValueError(f"at most {MAX_DEVICES} devices: remove one first")
    con.execute("""INSERT INTO devices(username,endpoint,p256dh,auth,label,created) VALUES (?,?,?,?,?,?)
        ON CONFLICT(endpoint) DO UPDATE SET username=excluded.username, p256dh=excluded.p256dh, auth=excluded.auth, label=excluded.label""",
        (user, ep, keys["p256dh"], keys["auth"], str(label or "This device")[:60], int(time.time())))
    if not had:                                           # the first device: nothing from before it is pushed
        con.execute("INSERT INTO people(username,pushed_to) VALUES (?,?) ON CONFLICT(username) DO UPDATE SET pushed_to=excluded.pushed_to", (user, _latest(con)))
    con.commit()

def remove_device(con, user, device_id=None, endpoint=None):
    n = con.execute("DELETE FROM devices WHERE username=? AND (id=? OR endpoint=?)", (user, device_id, endpoint)).rowcount
    con.commit()
    return n

def devices(con, user):
    return [dict(r) for r in con.execute("SELECT id, label, created, last_ok, last_error, endpoint FROM devices WHERE username=? ORDER BY id", (user,))]

def in_quiet(p, now):
    q = p["quiet"]
    if not q["on"] or q["start"] == q["end"]:
        return False
    t = time.strftime("%H:%M", time.localtime(now))
    return q["start"] <= t < q["end"] if q["start"] < q["end"] else (t >= q["start"] or t < q["end"])

def push_text(kinds):
    """The words on the lock screen: how many of what, never a name, a title or a file."""
    n = {k: kinds.count(k) for k in KINDS}
    parts = [_plural(n["ai"], "triage item") + " ready for review"] if n["ai"] else []
    parts += [_plural(n["evidence"], "evidence item") + " filed"] if n["evidence"] else []
    parts += [_plural(n["problem"], "problem") + " to look at"] if n["problem"] else []
    return " · ".join(parts)

def push_to(con, user, message, send=None):
    """Send one message to every device of one person. Forgets devices that unsubscribed. Returns [(label, status, error)]."""
    priv, pub = vapid_keys(con)
    out = []
    for d in con.execute("SELECT * FROM devices WHERE username=?", (user,)).fetchall():
        status, err = (send or webpush.send)(d, message, priv, pub)
        if status == "gone":
            con.execute("DELETE FROM devices WHERE id=?", (d["id"],))
        elif status == "sent":
            con.execute("UPDATE devices SET last_ok=?, last_error='' WHERE id=?", (int(time.time()), d["id"]))
        else:
            con.execute("UPDATE devices SET last_error=? WHERE id=?", (err, d["id"]))
        con.commit()                                      # between devices, so a slow push service never holds the file locked
        out.append((d["label"], status, err))
    return out

def deliver(case, now=None, send=None, active=None):
    """Push what each person has not been told yet, as one message per person, no more often than they chose and not in their quiet hours (it waits and
    goes out as one summary afterwards). `active(username)` says whether the account may still receive. Returns how many people were messaged."""
    if webpush.available():
        return 0
    now, told = now or time.time(), 0
    con = connect(case)
    try:
        for user in [r[0] for r in con.execute("SELECT DISTINCT username FROM devices").fetchall()]:
            if active and not active(user):
                continue
            p = prefs(con, user)
            me = con.execute("SELECT pushed_to, pushed_at FROM people WHERE username=?", (user,)).fetchone()
            if now - me["pushed_at"] < p["group_minutes"] * 60 or in_quiet(p, now):
                continue
            top = _latest(con)
            rows = [r for r in con.execute("SELECT id, kind, link FROM notices n WHERE id>? AND id<=? AND NOT EXISTS (SELECT 1 FROM reads r WHERE r.username=? AND r.notice_id=n.id)", (me["pushed_to"], top, user))
                    if p["kinds"][r["kind"]] == "push"]
            sent = True
            if rows:
                res = push_to(con, user, {"title": APP, "body": push_text([r["kind"] for r in rows]), "link": rows[0]["link"] if len(rows) == 1 else "#notifications", "unread": unread(con, user)}, send)
                sent = any(s == "sent" for _, s, _ in res)
                told += sent
                con.execute("UPDATE people SET pushed_at=? WHERE username=?", (int(now), user))      # also after a failure: try again after the interval, not every few seconds
            if sent:
                con.execute("UPDATE people SET pushed_to=? WHERE username=?", (top, user))
            con.commit()
        return told
    finally:
        con.close()
