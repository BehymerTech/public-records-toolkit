"""Board watch: check a public meeting portal (BoardDocs, Diligent Community) for new or amended meetings, file each meeting's agenda and the
files it links to as evidence (through the portal's own connector, so every file has its custody record), run the case's saved name searches
over their text, and send every mention found to Triage. Deterministic: no AI reads the agendas; a person reads the mentions.

    watch_terms           the case's saved searches, shared by every watch. A name ("Orla Quennell" or "Quennell, Orla") is found as
                          First [middle names or initials] Last, Last, First and Last First, with a hyphen or a space in a double surname,
                          and under every name variant recorded on Workflows > Sweeps. Words are found as written (case ignored).
    board_watches         one portal (and BoardDocs committee) per watch, with its Triage task WATCH-<name>
    board_watch_meetings  every meeting seen, with the fingerprint of its agenda and file list: a later change files the meeting again
    board_watch_hits      every mention: the term, the file, the page, the line (withheld words blanked) and the link; a mention already
                          reported is not reported again when an amended agenda repeats it
"""
import datetime, json, re
from pathlib import Path
from . import caserules, store, triage

PLATFORMS = {"boarddocs": "us/boarddocs", "diligent": "us/diligent-community"}
RESERVED = ("terms",)
MAX_PER_TERM_FILE = 25

def now():
    return datetime.datetime.now().isoformat(timespec="seconds")

def slug(s):
    return re.sub(r"[^a-z0-9-]+", "-", (s or "").lower()).strip("-")[:40]

def _ready(con):
    return con is not None and con.execute("SELECT 1 FROM sqlite_master WHERE name='board_watches'").fetchone() is not None

# ---- watches ------------------------------------------------------------------------------------------------------------------------------------------

def create(con, name, platform, site, committee="", start="", title="", actor=""):
    name = slug(name)
    if not name:
        raise ValueError("give the watch a short name")
    if name in RESERVED:
        raise ValueError(f"{name} is a word the page uses: choose another name")
    if platform not in PLATFORMS:
        raise ValueError("platform must be boarddocs or diligent")
    site = (site or "").strip().rstrip("/")
    if not re.match(r"https://[\w.-]+(/|$)", site):
        raise ValueError("the site must be an https address")
    if platform == "boarddocs" and not re.fullmatch(r"https://[\w.-]+/[\w/-]+/Board\.nsf", site):
        raise ValueError("a BoardDocs site looks like https://go.boarddocs.com/<state>/<district>/Board.nsf")
    if platform == "boarddocs" and not re.fullmatch(r"[A-Z0-9]{6,20}", committee or ""):
        raise ValueError("a BoardDocs watch needs the committee id (letters and digits, from the site's meeting list)")
    start = start or (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start):
        raise ValueError("start must be a date (YYYY-MM-DD)")
    if con.execute("SELECT 1 FROM board_watches WHERE name=?", (name,)).fetchone():
        raise ValueError(f"there is already a watch named {name}")
    title = title or name
    aid, wid = store.new_id(), store.new_id()
    con.execute("""INSERT INTO actions(id,ref,kind,title,sent_date,status,status_text,status_basis,next_step,updated,loaded_from,ai_class,ai_class_basis)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (aid, f"WATCH-{name}", "follow_up", f"Board watch: {title}", store.today(), "pending", "Watch set up", "manual",
                 "Each new or amended meeting is filed as evidence; a meeting that mentions a saved name opens a sub-task here.", store.today(), "boardwatch", "human", "manual"))
    con.execute("INSERT INTO board_watches(id,name,title,platform,site,committee,start,action_id,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (wid, name, title, platform, site, committee or "", start, aid, now(), now()))
    triage.log(con, aid, f"Board watch {name} created", actor)
    return wid

def get(con, key):
    r = con.execute("SELECT * FROM board_watches WHERE id=? OR name=?", (key, key)).fetchone()
    if r is None:
        return None
    cols = [d[0] for d in con.execute("SELECT * FROM board_watches LIMIT 0").description]
    return dict(zip(cols, r))

def watches(con):
    if not _ready(con):
        return []
    out = []
    for r in con.execute("""SELECT w.id, w.name, w.title, w.platform, w.site, w.committee, w.start, w.checked, w.last_result, a.ref,
                            (SELECT COUNT(*) FROM board_watch_meetings m WHERE m.watch_id=w.id), (SELECT COUNT(*) FROM board_watch_hits h WHERE h.watch_id=w.id)
                            FROM board_watches w LEFT JOIN actions a ON a.id=w.action_id ORDER BY w.name"""):
        out.append(dict(zip(("id", "name", "title", "platform", "site", "committee", "start", "checked", "last_result", "task", "meetings", "hits"), r)))
    return out

def meetings(con, watch_id):
    return [dict(zip(("meeting_key", "meeting_date", "title", "ev_ids", "files", "hits", "checked"), r)) for r in con.execute(
        "SELECT meeting_key, meeting_date, title, ev_ids, files, hits, checked FROM board_watch_meetings WHERE watch_id=? ORDER BY meeting_date DESC, meeting_key", (watch_id,))]

def hits(con, watch_id, meeting_key=None):
    sql = """SELECT h.id, h.meeting_key, m.meeting_date, m.title, h.term, h.ev_id, h.file, h.page, h.excerpt, h.url, a.ref, h.created
             FROM board_watch_hits h LEFT JOIN board_watch_meetings m ON m.watch_id=h.watch_id AND m.meeting_key=h.meeting_key LEFT JOIN actions a ON a.id=h.action_id
             WHERE h.watch_id=?""" + (" AND h.meeting_key=?" if meeting_key else "") + " ORDER BY m.meeting_date DESC, h.term, h.file, h.page"
    return [dict(zip(("id", "meeting_key", "meeting_date", "meeting_title", "term", "ev_id", "file", "page", "excerpt", "url", "task", "created"), r))
            for r in con.execute(sql, (watch_id, meeting_key) if meeting_key else (watch_id,))]

def remove(con, watch_id, actor=""):
    w = get(con, watch_id)
    if w is None:
        raise LookupError("no such watch")
    con.execute("DELETE FROM board_watch_hits WHERE watch_id=?", (w["id"],))
    con.execute("DELETE FROM board_watch_meetings WHERE watch_id=?", (w["id"],))
    con.execute("DELETE FROM board_watches WHERE id=?", (w["id"],))
    if w["action_id"]:
        triage.log(con, w["action_id"], f"Board watch {w['name']} removed (its evidence stays in the case)", actor)

# ---- saved searches -----------------------------------------------------------------------------------------------------------------------------------

def terms(con, active_only=False):
    if not _ready(con):
        return []
    return [dict(zip(("id", "term", "kind", "note", "active", "created"), r)) for r in con.execute(
        "SELECT id, term, kind, note, active, created FROM watch_terms" + (" WHERE active=1" if active_only else "") + " ORDER BY kind, term COLLATE NOCASE")]

def save_term(con, term, kind="name", note=""):
    term = " ".join((term or "").split())
    if kind not in ("name", "words"):
        raise ValueError("kind must be name or words")
    if len(re.sub(r"\W", "", term)) < 3:
        raise ValueError("a search needs at least three letters")
    if kind == "name" and len(name_parts(term)[0]) < 2:
        raise ValueError("write a name as First Last or Last, First")
    tid = store.new_id()
    con.execute("INSERT INTO watch_terms(id,term,kind,note,active,created) VALUES (?,?,?,?,1,?) ON CONFLICT(term) DO UPDATE SET kind=excluded.kind, note=excluded.note, active=1",
                (tid, term, kind, note or "", store.today()))
    return con.execute("SELECT id FROM watch_terms WHERE term=?", (term,)).fetchone()[0]

def set_term(con, term_id, active=None, note=None):
    if con.execute("SELECT 1 FROM watch_terms WHERE id=?", (term_id,)).fetchone() is None:
        raise LookupError("no such search")
    if active is not None:
        con.execute("UPDATE watch_terms SET active=? WHERE id=?", (1 if active else 0, term_id))
    if note is not None:
        con.execute("UPDATE watch_terms SET note=? WHERE id=?", (note, term_id))

def delete_term(con, term_id):
    con.execute("DELETE FROM watch_terms WHERE id=?", (term_id,))

def name_parts(term):
    """('First', 'Last') from 'First [Middle] Last' or 'Last, First [Middle]'; ('', '') when it is not a name."""
    if "," in term:
        last, rest = [x.strip() for x in term.split(",", 1)]
        first = rest.split()[0] if rest.split() else ""
    else:
        w = term.split()
        if len(w) < 2:
            return "", ""
        first, last = w[0], w[-1]
    return (first, last) if first and last else ("", "")

def _surname(last):
    return r"[-\s]+".join(re.escape(p) for p in re.split(r"[-\s]+", last) if p)

def _name_rx(first, last):
    f, l = re.escape(first), _surname(last)
    return rf"\b{f}(?:\s+[A-Z][\w.'-]*){{0,2}}\s+{l}\b|\b{l}(?:\s*,\s*|\s+){f}\b"

def patterns(con):
    """[(term, compiled pattern)] for the active saved searches."""
    variants = []
    try:
        variants = con.execute("SELECT alias, canonical FROM name_variants").fetchall()
    except Exception:
        pass
    out = []
    for t in terms(con, active_only=True):
        if t["kind"] == "words":
            out.append((t["term"], re.compile(r"(?<!\w)" + r"\s+".join(re.escape(w) for w in t["term"].split()) + r"(?!\w)", re.I)))
            continue
        first, last = name_parts(t["term"])
        forms = {(first.lower(), last.lower()): (first, last)}
        key = f"{last}, {first}".lower()
        for alias, canon in variants:
            if key in (alias.lower(), canon.lower()):
                for other in (alias, canon):
                    f2, l2 = name_parts(other)
                    if f2:
                        forms[(f2.lower(), l2.lower())] = (f2, l2)
        out.append((t["term"], re.compile("|".join(_name_rx(f, l) for f, l in forms.values()), re.I)))
    return out

# ---- searching a filed meeting ------------------------------------------------------------------------------------------------------------------------

def search_text(text, pats, limit=MAX_PER_TERM_FILE):
    """[(term, page, line)] for every line of the text a saved search matches (at most `limit` per term)."""
    found, per = [], {}
    starts = [0] + [m.end() for m in re.finditer(r"\n|\f", text)]
    for term, rx in pats:
        for m in rx.finditer(text):
            if per.get(term, 0) >= limit:
                break
            i = max(s for s in starts if s <= m.start()) if starts else 0
            j = min([k for k in (text.find("\n", m.end()), text.find("\f", m.end())) if k >= 0] or [len(text)])
            line = " ".join(text[i:j].split())
            if len(line) > 240:
                c = m.start() - i
                line = ("…" if c > 100 else "") + " ".join(text[i:j].split())[max(0, c - 100):c + 140] + "…"
            item = (term, text.count("\f", 0, m.start()) + 1, line)
            if item not in found:
                found.append(item); per[term] = per.get(term, 0) + 1
    return found

def _meeting_of(fname, listed):
    m = re.match(r"agenda-[\d-]+-(\w+)\.txt$", fname)
    if m:
        return m.group(1)
    return listed.get(fname[:-4] if fname.endswith(".txt") else fname, {}).get("meeting")

def record_run(con, watch, ev_id, folder, actor="board-watch"):
    """After the portal's connector filed `ev_id`: note each filed meeting, search its text, record new mentions and open a sub-task per meeting
    that has any. Returns {"meetings": n, "files": n, "new_hits": n, "tasks": [refs]}."""
    meta = json.loads((Path(folder) / "originals" / "meetings.json").read_text())
    listed = {x["file"]: x for x in meta.get("files", [])}
    filed = [str(k) for k in meta.get("filed", [])]
    info = {}
    for m in meta.get("meetings", []):
        k = str(m.get("unique") or m.get("Id"))
        d = m.get("numberdate")
        info[k] = {"date": f"{d[:4]}-{d[4:6]}-{d[6:]}" if d else str(m.get("MeetingDate", ""))[:10], "title": m.get("name") or m.get("CleanName") or m.get("Name") or "",
                   "url": f"{meta['site']}/PRINT-AgendaDetailed?open&id={k}" if meta.get("site") else meta.get("base_url", "")}
    pats = patterns(con)
    withheld = [r["target_id"] for r in caserules.rules(con, active_only=True) if r["kind"] == "withhold_term"]
    by_meeting = {}
    for path, text in con.execute("SELECT path, text_md FROM evidence_files WHERE ev_id=? AND role='text' AND text_md IS NOT NULL", (ev_id,)):
        fname = path.rsplit("/", 1)[-1]
        k = _meeting_of(fname, listed)
        if k is None:
            continue
        url = listed.get(fname[:-4], {}).get("url") or info.get(k, {}).get("url", "")
        for term, page, line in search_text(text, pats):
            by_meeting.setdefault(k, []).append((term, fname[:-4] if fname.endswith(".txt") else fname, page, caserules.redact(line, withheld)[0], url))
    tasks, total = [], 0
    for k in filed:
        i = info.get(k, {"date": "", "title": "", "url": ""})
        nfiles = sum(1 for x in listed.values() if str(x["meeting"]) == k)
        old = con.execute("SELECT ev_ids FROM board_watch_meetings WHERE watch_id=? AND meeting_key=?", (watch["id"], k)).fetchone()
        evs = "; ".join(x for x in ((old[0] if old else "").split("; ") + [ev_id]) if x)
        con.execute("""INSERT INTO board_watch_meetings(watch_id,meeting_key,meeting_date,title,fingerprint,ev_ids,files,checked) VALUES (?,?,?,?,?,?,?,?)
                       ON CONFLICT(watch_id,meeting_key) DO UPDATE SET meeting_date=excluded.meeting_date,title=excluded.title,fingerprint=excluded.fingerprint,
                       ev_ids=excluded.ev_ids,files=excluded.files,checked=excluded.checked""",
                    (watch["id"], k, i["date"], i["title"], (meta.get("fingerprints") or {}).get(k, ""), evs, nfiles, now()))
        new = []
        for term, fname, page, line, url in by_meeting.get(k, []):
            hid = store.new_id()
            cur = con.execute("INSERT OR IGNORE INTO board_watch_hits(id,watch_id,meeting_key,term,ev_id,file,page,excerpt,url,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (hid, watch["id"], k, term, ev_id, fname, page, line, url, now()))
            if cur.rowcount:
                new.append((hid, term, fname, page, line, url))
        con.execute("UPDATE board_watch_meetings SET hits=(SELECT COUNT(*) FROM board_watch_hits WHERE watch_id=? AND meeting_key=?) WHERE watch_id=? AND meeting_key=?",
                    (watch["id"], k, watch["id"], k))
        if new:
            ref = _task(con, watch, i, k, ev_id, new, amended=old is not None, actor=actor)
            tasks.append(ref)
            total += len(new)
    return {"meetings": len(filed), "files": len(listed), "new_hits": total, "tasks": tasks}

def _task(con, w, info, key, ev_id, new, amended, actor):
    base = f"WATCH-{w['name']}-"
    n = 1 + max([int(r[0][len(base):]) for r in con.execute("SELECT ref FROM actions WHERE ref LIKE ?", (base + "%",)) if r[0][len(base):].isdigit()] or [0])
    aid = store.new_id()
    names = sorted({x[1] for x in new})
    lines = [f"- **{t}** in {f}" + (f", page {p}" if p > 1 else "") + f": {l}" + (f" ({u})" if u else "") for _, t, f, p, l, u in new[:150]]
    if len(new) > 150:
        lines.append(f"- and {len(new) - 150} more (Workflows > Board watch)")
    body = (f"{'Amended agenda' if amended else 'Meeting'} {info['date']} {info['title']}, filed as {ev_id}. Read each mention in the original and decide what it means "
            "(a mention is a name match, not proof that it is the same person).\n\n" + "\n".join(lines))
    con.execute("""INSERT INTO actions(id,ref,kind,title,sent_date,status,status_text,status_basis,next_step,updated,loaded_from,ai_class,ai_class_basis,parent_id,source_evidence)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (aid, f"{base}{n}", "follow_up", f"Board meeting {info['date']}{' (amended)' if amended else ''}: {len(new)} mention{'s' if len(new) != 1 else ''} of {', '.join(names)[:150]}",
                 store.today(), "new", "Found by the board watch", "manual", body, store.today(), "boardwatch", "human", "manual", w["action_id"], ev_id))
    con.executemany("UPDATE board_watch_hits SET action_id=? WHERE id=?", [(aid, x[0]) for x in new])
    triage.log(con, aid, f"Opened by board watch {w['name']}", actor)
    if w["action_id"]:
        triage.log(con, w["action_id"], f"Sub-task added: {base}{n}", actor)
    return f"{base}{n}"

def known(con, watch_id):
    return {r[0]: r[1] for r in con.execute("SELECT meeting_key, fingerprint FROM board_watch_meetings WHERE watch_id=? AND fingerprint!=''", (watch_id,))}

def finish(con, watch_id, result):
    con.execute("UPDATE board_watches SET checked=?, last_result=?, updated=? WHERE id=?", (now(), result[:400], now(), watch_id))
