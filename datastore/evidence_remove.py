"""Take a worthless evidence item out of the case without destroying it. Standard library only.

remove(con, case_dir, ev_id, reason) refuses when anything a person relied on cites the item (a finding, a claim, a link, an action, a board note, a comment, or a
fact that is not just the capture's own record). Otherwise it deletes the item's rows (evidence, its files and text, its custody events, the capture's captured_page
fact) and MOVES its folder to investigation/evidence/removed/<folder> with a REMOVED.json saying who, when and why, so it can be put back by hand. A web_captures row
that pointed at it is kept, marked removed. The search index must be rebuilt by the caller (store.rebuild_search)."""
import datetime, json, shutil
from pathlib import Path
from . import layout

# the review task the system opens for every new evidence item, as long as no person added anything of their own to it: no comments and no change applied from it.
# Opened, worked on, accepted, rejected or closed does not matter: the task only exists because of the item.
_UNTOUCHED = ("SELECT a.id FROM actions a WHERE a.loaded_from='ai-queue' AND a.ref LIKE 'DOC-%' AND NOT EXISTS (SELECT 1 FROM comments c WHERE c.target_id=a.id) "
              "AND NOT EXISTS (SELECT 1 FROM ai_enrichments x WHERE x.action_id=a.id AND x.status='applied')")

def blockers(con, ev_id):
    """What cites this item and would be left pointing at nothing: [(what, count)]."""
    like = f"%{ev_id}%"
    out = []
    for label, sql in (("findings", "SELECT COUNT(*) FROM findings WHERE source_evidence LIKE ?"), ("claims", "SELECT COUNT(*) FROM claims WHERE source_evidence LIKE ?"),
                       ("links", "SELECT COUNT(*) FROM links WHERE source_evidence LIKE ?"), ("actions", "SELECT COUNT(*) FROM actions WHERE (source_evidence LIKE ? OR title LIKE ?) AND id NOT IN (" + _UNTOUCHED + ")"),
                       ("board notes", "SELECT COUNT(*) FROM board_notes WHERE source_evidence LIKE ?"),
                       ("facts", "SELECT COUNT(*) FROM facts WHERE source_evidence LIKE ? AND NOT (source_evidence=? AND ((field='captured_page' AND loaded_from='web-capture') OR (field='mention' AND loaded_from='connector:tool-file-evidence')))"),
                       ("proposed changes", "SELECT COUNT(*) FROM ai_enrichments WHERE evidence=? AND status!='dismissed'")):
        n = con.execute(sql, (ev_id,) if label == "proposed changes" else (like, like) if label == "actions" else (like, ev_id) if label == "facts" else (like,)).fetchone()[0]
        if n:
            out.append((label, n))
    return out

def drop_review_task(con, ev_id):
    """Delete the system's review task DOC-<ev_id> with its comments and proposals (only when the person removing the evidence has said so)."""
    for (aid,) in con.execute("SELECT id FROM actions WHERE ref=? AND loaded_from='ai-queue'", ("DOC-" + ev_id,)).fetchall():
        con.execute("DELETE FROM comments WHERE target_id=?", (aid,))
        con.execute("DELETE FROM ai_enrichments WHERE action_id=?", (aid,))
        con.execute("DELETE FROM action_events WHERE action_id=?", (aid,))
        con.execute("DELETE FROM actions WHERE id=?", (aid,))

def remove(con, case_dir, ev_id, reason, actor="", with_review_task=False):
    row = con.execute("SELECT folder, title FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if row is None:
        raise LookupError(f"no such evidence item {ev_id}")
    con.execute("SAVEPOINT ev_remove")                             # a refusal leaves everything as it was, the review task included
    if with_review_task:
        drop_review_task(con, ev_id)
    b = blockers(con, ev_id)
    if b:
        con.execute("ROLLBACK TO ev_remove"); con.execute("RELEASE ev_remove")
        raise ValueError(f"{ev_id} is cited by " + ", ".join(f"{n} {w}" for w, n in b) + ": deal with those first")
    con.execute("RELEASE ev_remove")
    case = Path(case_dir)
    n_facts = con.execute("DELETE FROM facts WHERE source_evidence=? AND ((field='captured_page' AND loaded_from='web-capture') OR (field='mention' AND loaded_from='connector:tool-file-evidence'))", (ev_id,)).rowcount
    con.execute("DELETE FROM actions WHERE id IN (" + _UNTOUCHED + ") AND (source_evidence LIKE ? OR title LIKE ?)", (f"%{ev_id}%", f"%{ev_id}%"))
    con.execute("UPDATE web_captures SET status='removed', note=?, ev_id='' WHERE ev_id=?", (f"{ev_id} removed: {reason}", ev_id))
    con.execute("DELETE FROM evidence_files WHERE ev_id=?", (ev_id,))
    con.execute("DELETE FROM evidence_events WHERE ev_id=?", (ev_id,))
    con.execute("DELETE FROM evidence WHERE ev_id=?", (ev_id,))
    moved = ""
    src = case / row[0]
    if src.is_dir():
        dest_root = layout.evidence_items_dir(case).parent / "removed"
        dest_root.mkdir(parents=True, exist_ok=True)
        dest = dest_root / src.name
        shutil.move(str(src), str(dest))
        (dest / "REMOVED.json").write_text(json.dumps({"ev_id": ev_id, "title": row[1], "reason": reason, "by": actor, "at": datetime.datetime.now().isoformat(timespec="seconds")}, indent=1))
        moved = str(dest)
    return {"ev_id": ev_id, "facts_removed": n_facts, "moved_to": moved}
