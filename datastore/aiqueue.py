"""The AI review queue on the Actions list. Standard library only.

Every action is classified `ai` (an AI pass may work it first) or `human` (a person has to do it: anything that sends, files, pays, calls or meets).
`ai` tasks that are not complete are queued; the sweep (tools/ai_sweep.py) claims a few at a time, an AI writes up what it found, and `submit` stores the
write-up with review_state `needed`. An AI result is a SUGGESTION: it never changes an action's status, never creates a fact and never sends anything. A person
accepts or rejects it on the Actions page; rejecting sends the task back to `human` so it is not queued again.
A person's own classification (ai_class_basis = manual) is never overwritten by the rules.
"""
import datetime, re
from . import store

HUMAN = re.compile(r"\b(ask|request|watch|wait|remind|send|email|e-mail|mail|call|phone|file|filing|submit|pay|payment|sue|lawsuit|complaint|attorney|lawyer|meet|meeting|interview|sign|notar\w+|certified|serve|deliver|post|publish|report to|contact)\b", re.I)
AI = re.compile(r"\b(verify|cross-?check|identif\w+|match|compare|summari[sz]e|review|reconcile|look ?up|check|research|find|extract|de-?dupe|duplicates?|timeline|analy[sz]e|trace|confirm|classif\w+|read|index|tag|link|connect\w*|map|cite|search|resolve|determine|figure out)\b", re.I)
STALE_MINUTES = 90

def now():
    return datetime.datetime.now().isoformat(timespec="seconds")

def classify(kind, title="", next_step="", status_text=""):
    """('ai' | 'human', why) from the wording. Anything that reaches outside the case needs a person; drafts are written by the AI and checked by a person."""
    text = f"{title} {next_step}"
    if kind in ("outreach",):
        return "human", "outreach goes out under a person's name"
    if HUMAN.search(next_step) and not AI.search(next_step):
        return "human", "next step involves sending, filing, paying or meeting"
    if kind == "draft":
        return "ai", "a draft the AI can write for a person to check"
    if HUMAN.search(title) and not AI.search(title):
        return "human", "the task wording is an outward step"
    if AI.search(text):
        return "ai", "analysis or checking inside the case"
    return "human", "no analysis wording; left for a person"

def classify_all(con):
    """Classify every action that has no manual choice, and queue the `ai` ones that are open. Returns counts. The caller commits."""
    out = {"ai": 0, "human": 0, "queued": 0}
    rows = con.execute("SELECT id, kind, title, next_step, status_text, ai_class, ai_class_basis, ai_state, status, review_state FROM actions").fetchall()
    for id_, kind, title, nxt, st, cls, basis, state, status, rev in rows:
        if basis != "manual":
            cls, _ = classify(kind, title, nxt, st)
            con.execute("UPDATE actions SET ai_class=?, ai_class_basis='rule' WHERE id=? AND (ai_class!=? OR ai_class_basis!='rule')", (cls, id_, cls))
        out[cls] = out.get(cls, 0) + 1
        if cls == "ai" and status != "complete" and state == "" and rev == "":
            con.execute("UPDATE actions SET ai_state='queued' WHERE id=?", (id_,)); out["queued"] += 1
        elif cls == "human" and state in ("queued", "working"):
            con.execute("UPDATE actions SET ai_state='' WHERE id=?", (id_,))
    return out

def set_class(con, action_id, cls):
    """A person's choice: ai or human. Sets it manual so the rules leave it alone."""
    if cls not in ("ai", "human"):
        raise ValueError("class must be ai or human")
    cur = con.execute("UPDATE actions SET ai_class=?, ai_class_basis='manual', ai_state=CASE WHEN ?='ai' AND status!='complete' AND ai_state='' AND review_state='' THEN 'queued' WHEN ?='human' AND ai_state IN ('queued','working') THEN '' ELSE ai_state END, updated=? WHERE id=?",
                      (cls, cls, cls, store.today(), action_id))
    return cur.rowcount

def add_task(con, title, next_step="", subject_entity_id=None, source_evidence="", ref=None):
    """A new follow-up task for the AI pass (for example, from a warning a pipeline step raised). Returns its id."""
    n = con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='ai-queue'").fetchone()[0] + 1
    ref = ref or f"AI-{n}"
    if con.execute("SELECT 1 FROM actions WHERE loaded_from='ai-queue' AND ref=?", (ref,)).fetchone():
        return None
    aid = store.new_id() if hasattr(store, "new_id") else __import__("uuid").uuid4().hex
    con.execute("INSERT INTO actions(id,ref,kind,title,subject_entity_id,sent_date,status,status_text,status_basis,next_step,source_evidence,updated,loaded_from,ai_class,ai_class_basis,ai_state) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, ref, "follow_up", title[:300], subject_entity_id, store.today(), "new", "Added for the AI pass", "manual", next_step[:500], source_evidence, store.today(), "ai-queue", "ai", "manual", "queued"))
    return aid

def context(con, row):
    """What the AI is shown about one task: the action, its recent history, and the facts on its subject (capped)."""
    a = dict(zip(("id", "ref", "kind", "title", "status", "status_text", "next_step", "source_evidence", "subject_entity_id"), row))
    a["events"] = [dict(zip(("date", "kind", "summary"), r)) for r in con.execute("SELECT event_date, kind, summary FROM action_events WHERE action_id=? ORDER BY event_date DESC, rowid DESC LIMIT 10", (a["id"],))]
    if a["subject_entity_id"]:
        name = con.execute("SELECT name, type FROM entities WHERE id=?", (a["subject_entity_id"],)).fetchone()
        a["subject"] = {"name": name[0], "type": name[1]} if name else None
        a["subject_facts"] = [dict(zip(("field", "value", "date", "evidence"), r)) for r in con.execute(
            "SELECT field, substr(value,1,200), date, source_evidence FROM facts WHERE entity_id=? ORDER BY COALESCE(date,'') DESC LIMIT 40", (a["subject_entity_id"],))]
    del a["subject_entity_id"]
    return a

def claim(con, limit=5):
    """Take up to `limit` queued tasks (oldest first), mark them working and return their context. Tasks stuck `working` past STALE_MINUTES go back to the queue first."""
    cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=STALE_MINUTES)).isoformat(timespec="seconds")
    con.execute("UPDATE actions SET ai_state='queued' WHERE ai_state='working' AND COALESCE(ai_at,'')<?", (cutoff,))
    rows = con.execute("SELECT id, ref, kind, title, status, status_text, next_step, source_evidence, subject_entity_id FROM actions WHERE ai_state='queued' AND ai_class='ai' ORDER BY COALESCE(sent_date,'') DESC, ref LIMIT ?", (limit,)).fetchall()
    out = [context(con, r) for r in rows]
    for r in rows:
        con.execute("UPDATE actions SET ai_state='working', ai_at=? WHERE id=?", (now(), r[0]))
    return out

def submit(con, action_id, result_md, failed=False):
    """Store an AI write-up for a person to review. Never changes status. Returns False when the action is unknown or was not being worked."""
    state = "failed" if failed else "done"
    cur = con.execute("UPDATE actions SET ai_state=?, ai_result=?, ai_at=?, review_state=?, updated=? WHERE id=? AND ai_state='working'",
                      (state, str(result_md)[:20000], now(), "needed", store.today(), action_id))
    return cur.rowcount == 1

def review(con, action_id, accepted):
    """A person's decision on an AI result. Rejecting returns the task to `human` (manual) so it is not queued again."""
    r = con.execute("SELECT review_state FROM actions WHERE id=?", (action_id,)).fetchone()
    if r is None:
        return None
    if accepted:
        con.execute("UPDATE actions SET review_state='accepted', updated=? WHERE id=?", (store.today(), action_id))
    else:
        con.execute("UPDATE actions SET review_state='rejected', ai_class='human', ai_class_basis='manual', ai_state='', updated=? WHERE id=?", (store.today(), action_id))
    return "accepted" if accepted else "rejected"

def counts(con):
    q = lambda sql: con.execute(sql).fetchone()[0]
    return {"ai": q("SELECT COUNT(*) FROM actions WHERE ai_class='ai'"), "queued": q("SELECT COUNT(*) FROM actions WHERE ai_state='queued'"),
            "working": q("SELECT COUNT(*) FROM actions WHERE ai_state='working'"), "to_review": q("SELECT COUNT(*) FROM actions WHERE review_state='needed'")}
