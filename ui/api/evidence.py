"""API for the Evidence page: list and search evidence items, open one with its files and what cites it, preview text, serve originals."""
import json, mimetypes, re
from pathlib import Path
from datastore import aiqueue, ingest, store
from ui.responses import MEDIA_TYPES, Raw, RawFile
from . import _db
from .. import who

def tier_of(col):
    """Normalize the free-text tier column to T1..T4 or 'untiered'."""
    return f"CASE WHEN {col} GLOB 'T[0-9]*' THEN substr({col},1,2) ELSE 'untiered' END"

SORTS = {"ev_id": "e.ev_id", "title": "e.title COLLATE NOCASE", "type": "e.type", "tier": tier_of("e.tier"), "collected": "e.collected", "ai_reviewed": "COALESCE(e.ai_reviewed,'')",
         "files": "(SELECT COUNT(*) FROM evidence_files f WHERE f.ev_id=e.ev_id)"}
MAX_RAW = 50 * 1024 * 1024
MAX_TEXT = 200 * 1024
MAX_TIMED = 2 * 1024 * 1024         # a transcript is shown whole: the end of a four-hour meeting is past the usual limit
TIMED = re.compile(r"^\[\d{1,2}(?::\d{2}){1,2}\] ", re.M)          # a line of a recording's transcript: "[1:05:12] words"
# Captured pages can contain scripts; never let the browser run them from this origin.
AS_TEXT = {".html", ".htm", ".svg", ".xml", ".js", ".mjs", ".css", ".xhtml"}
INLINE = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".txt", ".md", ".csv", ".json", ".mp4", ".mp3", ".wav", ".vtt"}

def register(routes, ctx):
    def listing(ctx, m, body, q=None):
        q = q or {}
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False, "rows": [], "total": 0, "tiers": {}}
        try:
            where, args = [], []
            if q.get("tier"):
                where.append(f"({tier_of('e.tier')})=?"); args.append(q["tier"])
            if q.get("q"):
                like = _db.like(q["q"])
                parts = ["e.ev_id LIKE ? ESCAPE '\\'", "e.title LIKE ? ESCAPE '\\'", "e.slug LIKE ? ESCAPE '\\'", "e.source_location LIKE ? ESCAPE '\\'", "e.content_md LIKE ? ESCAPE '\\'"]
                args += [like] * 5
                if q.get("text") == "1":
                    parts.append("EXISTS (SELECT 1 FROM evidence_files t WHERE t.ev_id=e.ev_id AND t.text_md LIKE ? ESCAPE '\\')")
                    args.append(like)
                where.append("(" + " OR ".join(parts) + ")")
            w = "WHERE " + " AND ".join(where) if where else ""
            total = con.execute(f"SELECT COUNT(*) FROM evidence e {w}", args).fetchone()[0]
            limit, offset = _db.intval(q.get("limit"), 50, 1, 200), _db.intval(q.get("offset"), 0, 0, 10**9)
            order = _db.order_by(q, SORTS, "e.ev_id DESC", "e.ev_id DESC")
            rows = [dict(r) for r in con.execute(
                f"""SELECT e.ev_id, e.title, e.type, ({tier_of('e.tier')}) AS tier, e.tier AS tier_text, e.collected, e.ai_reviewed, e.source_location, e.status,
                           (SELECT COUNT(*) FROM evidence_files f WHERE f.ev_id=e.ev_id) AS file_count,
                           (SELECT a.id || '|' || a.status || '|' || a.ai_state || '|' || a.review_state FROM actions a WHERE a.loaded_from='ai-queue' AND a.ref='DOC-' || e.ev_id) AS triage
                    FROM evidence e {w} {order} LIMIT ? OFFSET ?""", args + [limit, offset])]
            for r in rows:      # the item's AI review task in Triage, if it has one
                t = (r.pop("triage") or "").split("|")
                r["triage"] = dict(zip(("id", "status", "ai_state", "review_state"), t)) if len(t) == 4 else None
            tiers = {k: v for k, v in con.execute(f"SELECT {tier_of('tier')} t, COUNT(*) FROM evidence GROUP BY t ORDER BY t")}
            return 200, {"datastore": True, "rows": rows, "total": total, "limit": limit, "offset": offset, "tiers": tiers}
        finally:
            con.close()

    def cited(con, ev_id):
        pat = f"%{ev_id}%"
        def hits(sql, *a):
            return [dict(r) for r in con.execute(sql, a)]
        return {
            "entities": hits("SELECT id, type, name FROM entities WHERE source_evidence LIKE ? ORDER BY name LIMIT 30", pat),
            "fact_count": con.execute("SELECT COUNT(*) FROM facts WHERE source_evidence LIKE ?", (pat,)).fetchone()[0],
            "actions": hits("SELECT id, ref, title, status FROM actions WHERE source_evidence LIKE ? ORDER BY ref LIMIT 30", pat),
            "board_notes": hits("SELECT id, kind, meeting_date, title FROM board_notes WHERE source_evidence LIKE ? ORDER BY meeting_date DESC LIMIT 30", pat),
        }

    def detail(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            e = con.execute("SELECT * FROM evidence WHERE ev_id=?", (m.group(1),)).fetchone()
            if e is None:
                return 404, {"error": "no such evidence item"}
            files = [dict(r) for r in con.execute(
                "SELECT id, path, role, ext, size_bytes, sha256, text_of, (text_md IS NOT NULL) AS has_text, substr(text_md,1,2000) AS head FROM evidence_files WHERE ev_id=? ORDER BY role, path", (e["ev_id"],))]
            for f in files:                                          # a timed transcript is shown line by line beside its recording
                f["timed"] = bool(TIMED.search(f.pop("head") or "")) and f["role"] == "text"
            d = dict(e)
            custody = [{"at": r["at"], "action": r["action"], "detail": json.loads(r["detail"] or "{}")} for r in con.execute("SELECT at, action, detail FROM evidence_events WHERE ev_id=? ORDER BY at, rowid", (e["ev_id"],))]
            return 200, {"evidence": d, "files": files, "custody": custody, "cited_by": cited(con, e["ev_id"]), "triage": aiqueue.doc_task(con, e["ev_id"])}
        finally:
            con.close()

    def file_row(con, ev, fid):
        return con.execute("SELECT * FROM evidence_files WHERE id=? AND ev_id=?", (fid, ev)).fetchone()

    def text(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = file_row(con, m.group(1), m.group(2))
            if r is None or r["text_md"] is None:
                return 404, {"error": "no stored text for this file"}
            t = r["text_md"]
            cap = MAX_TIMED if TIMED.search(t[:2000]) else MAX_TEXT
            return 200, {"path": r["path"], "text": t[:cap], "truncated": len(t) > cap, "chars": len(t)}
        finally:
            con.close()

    def raw(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 404, {"error": "no datastore"}
        try:
            r = file_row(con, m.group(1), m.group(2))
        finally:
            con.close()
        if r is None:
            return 404, {"error": "no such file"}
        root = ctx.case_dir.resolve()
        p = (ctx.case_dir / r["path"]).resolve()
        if r["text_md"] is not None and not p.is_file():       # kept in the database only (the summary and extracted text of newer items): served from there
            return 200, Raw(r["text_md"].encode(), "text/plain; charset=utf-8", {"Content-Disposition": f'inline; filename="{Path(r["path"]).name}"', "Content-Security-Policy": "sandbox"})
        if root not in p.parents or not p.is_file():          # the database path must stay inside the case folder
            return 404, {"error": "file not available"}
        ext = p.suffix.lower()
        if ext in MEDIA_TYPES:                                 # audio and video: streamed with Range support so the page can play and seek; no size cap
            return 200, RawFile(p, MEDIA_TYPES[ext], {"Content-Disposition": f'inline; filename="{p.name.replace(chr(34), "")}"'})
        if p.stat().st_size > MAX_RAW:
            return 413, {"error": f"file is {p.stat().st_size // 1048576} MB; open it from the case folder instead"}
        ext = p.suffix.lower()
        ctype = "text/plain; charset=utf-8" if ext in AS_TEXT else (mimetypes.guess_type(p.name)[0] or "application/octet-stream")
        disp = "inline" if (ext in INLINE or ext in AS_TEXT) else "attachment"
        data = p.read_bytes()
        hdr = {"Content-Disposition": f'{disp}; filename="{p.name}"', "Content-Security-Policy": "sandbox"}
        if (q or {}).get("preview") == "1" and ext == ".pdf" and data[:5] == b"%PDF-":
            hdr = {"Content-Disposition": f'inline; filename="{p.name}"', "X-Content-Type-Options": "nosniff"}      # the browser's PDF viewer will not start in a sandboxed response; only real PDFs get this
        return 200, Raw(data, ctype, hdr)

    def bundle(ctx, m, body, q=None):
        con = store.connect(_db.path(ctx))
        try:
            try:
                data, name = ingest.export_bundle(con, ctx.case_dir, m.group(1))
            except LookupError as e:
                return 404, {"error": str(e)}
            return 200, Raw(data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})
        finally:
            con.close()

    def citing(ctx, m, body, q=None):
        """What relies on this item, for the question asked before removing it."""
        from datastore import evidence_remove
        con = _db.ro(ctx)
        try:
            return 200, {"blockers": evidence_remove.blockers(con, m.group(1))}
        finally:
            con.close()

    def remove(ctx, m, body, q=None):
        """Take a worthless item out of the case (its folder is moved to investigation/evidence/removed, not destroyed). Refused while anything relied on cites it."""
        from datastore import evidence_remove, users
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot remove evidence"}
        reason = str((body or {}).get("reason", "")).strip()[:300] or "removed from the Evidence page"
        con = _db.rw(ctx)
        try:
            try:
                r = evidence_remove.remove(con, ctx.case_dir, m.group(1), reason, who.name(), bool((body or {}).get("with_review_task")), force=bool((body or {}).get("force")))
            except LookupError as e:
                return 404, {"error": str(e)}
            except ValueError as e:
                con.rollback()
                return 400, {"error": str(e)}
            con.commit()
            store.rebuild_search(con)
            con.commit()
            return 200, r
        finally:
            con.close()

    def to_triage(ctx, m, body, q=None):
        """Send to triage: queue the item for the AI pass (summary, facts, next steps), for a person to review in Triage."""
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot send evidence to triage"}
        con = _db.rw(ctx)
        try:
            try:
                r = aiqueue.send_evidence(con, m.group(1), str((body or {}).get("note") or ""), who.name())
            except LookupError as e:
                return 404, {"error": str(e)}
            con.commit()
            return 200, r
        finally:
            con.close()

    def match_names(ctx, m, body, q=None):
        """Match the case's names against this item's text now (for a capture whose matching was held until its text was checked)."""
        u = who.user()
        if u is not None and u["role"] == "viewer":
            return 403, {"error": "viewers cannot change the case"}
        from datastore import mentions
        con = _db.rw(ctx)
        try:
            try:
                r = mentions.match(con, m.group(1), who.name())
            except LookupError as e:
                return 404, {"error": str(e)}
            con.commit()
            return 200, r
        finally:
            con.close()

    routes.add("POST", r"/api/evidence/(EV-\d{4})/match-names", match_names)
    routes.add("POST", r"/api/evidence/(EV-\d{4})/triage", to_triage)
    routes.add("GET", r"/api/evidence/(EV-\d{4})/citing", citing)
    routes.add("POST", r"/api/evidence/(EV-\d{4})/remove", remove)
    routes.add("GET", r"/api/evidence", listing)
    routes.add("GET", rf"/api/evidence/(EV-\d{{4}})/bundle", bundle)
    routes.add("GET", r"/api/evidence/(EV-\d{4})", detail)
    routes.add("GET", r"/api/evidence/(EV-\d{4})/files/([0-9a-f-]{36})/text", text)
    routes.add("GET", r"/api/evidence/(EV-\d{4})/files/([0-9a-f-]{36})/raw", raw)
