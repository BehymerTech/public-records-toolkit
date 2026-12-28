"""The AI review queue on the Actions list. Standard library only.

Every action is classified `ai` (an AI pass may work it first) or `human` (a person has to do it: anything that sends, files, pays, calls or meets).
`ai` tasks that are not complete are queued; the sweep (tools/ai_sweep.py) claims a few at a time, an AI writes up what it found, and `submit` stores the
write-up with review_state `needed`. An AI result is a SUGGESTION: it never changes an action's status, never creates a fact and never sends anything. A person
accepts or rejects it on the Actions page; rejecting sends the task back to `human` so it is not queued again.
A person's own classification (ai_class_basis = manual) is never overwritten by the rules.
"""
import datetime, re
from pathlib import Path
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
        if cls == "ai" and status not in ("complete", "on_hold", "with_agency") and state == "" and rev == "":
            con.execute("UPDATE actions SET ai_state='queued' WHERE id=?", (id_,)); out["queued"] += 1
        elif cls == "human" and state in ("queued", "working"):
            con.execute("UPDATE actions SET ai_state='' WHERE id=?", (id_,))
    return out

def set_class(con, action_id, cls):
    """A person's choice: ai or human. Sets it manual so the rules leave it alone."""
    if cls not in ("ai", "human"):
        raise ValueError("class must be ai or human")
    cur = con.execute("UPDATE actions SET ai_class=?, ai_class_basis='manual', ai_state=CASE WHEN ?='ai' AND status NOT IN ('complete','on_hold','with_agency') AND ai_state='' AND review_state='' THEN 'queued' WHEN ?='human' AND ai_state IN ('queued','working') THEN '' ELSE ai_state END, updated=? WHERE id=?",
                      (cls, cls, cls, store.today(), action_id))
    if cls == "ai":
        _pending(con, action_id)
    return cur.rowcount

def _pending(con, action_id, actor=""):
    """Sending a task to the AI pass makes it pending (waiting on someone else) when it was new, as a confirmed status, so it leaves the to-do pile."""
    cur = con.execute("UPDATE actions SET status='pending', status_basis='manual', updated=? WHERE id=? AND status='new' AND ai_state IN ('queued','working')", (store.today(), action_id))
    if cur.rowcount:
        from . import triage
        triage.log(con, action_id, "Status set to pending: sent to the AI pass", actor)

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

def confirm_identity(con, entity_id, evidence=""):
    """Called when a record brought in a name that matched nobody exactly. If a close name exists (a middle initial, one letter off, an initial for a first name, a
    swapped name) and nothing in the records rules it out, add one task to confirm whether they are the same person. An exact match never gets here, and a name with no close
    neighbour is simply a new person. Returns the task id, or None."""
    from . import duplicates
    near = duplicates.near_matches(con, entity_id)
    if not near:
        return None
    me = con.execute("SELECT name FROM entities WHERE id=?", (entity_id,)).fetchone()[0]
    names = {r[0]: r[1] for r in con.execute("SELECT id, name FROM entities WHERE id IN (%s)" % ",".join("?" * len(near)), [n[0] for n in near])}
    close = "; ".join(f"{names[o]} ({r})" for o, r, _ in near[:3])
    return add_task(con, f"Confirm identity: is '{me}' the same person as {close}?",
                    next_step="Compare employer, role, dates and any ID on both records; say which facts agree and which do not. Do not merge.",
                    subject_entity_id=entity_id, source_evidence=evidence, ref=f"ID-{entity_id[:8]}")

DOC_NEXT = ("Read the document text. Start with a short summary: what the document is, who and what it covers, and what in it is new to the case. Then list, each with the exact words "
            "or page that supports it: (1) proposed findings (who, category, issue); (2) facts to record on people or organizations; (3) connections between named people, organizations, "
            "addresses or dates; (4) anything that contradicts what the case already holds. Say what is unclear, and end with the next steps it points to (records to request, "
            "people to check, questions to answer). Do not merge anyone.")
_OLD_DOC_NEXT = "Read the document text. List, each with"

def doc_task(con, ev_id):
    """The AI review task for one evidence item (ref DOC-<ev_id>), or None."""
    r = con.execute("SELECT id, ref, status, ai_state, review_state FROM actions WHERE loaded_from='ai-queue' AND ref=?", ("DOC-" + ev_id,)).fetchone()
    return dict(zip(("id", "ref", "status", "ai_state", "review_state"), r)) if r else None

def send_evidence(con, ev_id, note="", actor=""):
    """Send to triage (the Evidence page): queue an evidence item for the AI pass, which writes a summary, the facts, findings and connections it supports, and next steps,
    for a person to review. Adds the item's review task DOC-<ev_id>, or reopens and queues the existing one (the earlier write-up and every comment go with it). A note is
    added as the investigator's comment, which the AI reads first. Never sends anything outside the case. Returns {"id", "ref", "state": added | queued | already}.
    Raises LookupError for an unknown item. The caller commits."""
    from . import triage
    r = con.execute("SELECT title FROM evidence WHERE ev_id=?", (ev_id,)).fetchone()
    if r is None:
        raise LookupError(f"no evidence item {ev_id}")
    t = doc_task(con, ev_id)
    if t is None:
        aid = add_task(con, f"Review {ev_id} for findings, facts and connections: {(r[0] or '')[:120]}", DOC_NEXT, source_evidence=ev_id, ref=f"DOC-{ev_id}")
        triage.log(con, aid, "Sent to triage from the Evidence page", actor)
        _pending(con, aid, actor)
        state = "added"
    else:
        aid = t["id"]
        con.execute("UPDATE actions SET next_step=? WHERE id=? AND next_step LIKE ?", (DOC_NEXT, aid, _OLD_DOC_NEXT + "%"))      # older tasks get the summary and next-steps wording
        if t["ai_state"] in ("queued", "working"):
            state = "already"
        else:
            if t["status"] in ("complete", "on_hold", "with_agency"):
                con.execute("UPDATE actions SET status='new', updated=? WHERE id=?", (store.today(), aid))
                triage.log(con, aid, f"Reopened (was {t['status']}) to send to triage again", actor)
            hand_off(con, aid, "ai", actor)
            state = "queued"
    if note.strip():
        con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES (?,?,?,?,?,?,?)", (store.new_id(), "action", aid, note.strip()[:8000], actor, store.today(), "human"))
    return {"id": aid, "ref": "DOC-" + ev_id, "state": state}

def queue_reviews(con, ev_ids=None, note="", actor=""):
    """Queue a full AI review (the DOC- task) of these evidence items, or with ev_ids=None of every item the AI pass has never reviewed (evidence.ai_reviewed empty).
    Items already queued stay as they are. Returns {"queued": n, "added": n, "already": n, "missing": [ids]}."""
    if ev_ids is None:
        ev_ids = [r[0] for r in con.execute("SELECT ev_id FROM evidence WHERE COALESCE(ai_reviewed,'')='' ORDER BY ev_id")]
    out = {"queued": 0, "added": 0, "already": 0, "missing": []}
    for ev in ev_ids:
        try:
            out[send_evidence(con, ev, note, actor)["state"]] += 1
        except LookupError:
            out["missing"].append(ev)
    return out

def generate(con, doc_days=3):
    """Add tasks the AI pass should work, without duplicating any: one document review per evidence item collected in the last `doc_days` days (older material is not swept
    unless a person queues it), and one re-check per finding whose support has moved. Returns {"documents": n, "findings": n}."""
    out = {"documents": 0, "findings": 0}
    since = (datetime.date.today() - datetime.timedelta(days=doc_days)).isoformat()
    own_task = ('%"connector": "workflow-business-exemption"%',)        # a tax-exempt lookup: its BIZ task already holds what it found
    for ev, title in con.execute("SELECT ev_id, title FROM evidence v WHERE collected>=? AND NOT EXISTS (SELECT 1 FROM evidence_events x WHERE x.ev_id=v.ev_id AND x.detail LIKE ?) ORDER BY ev_id",
                                 (since,) + own_task).fetchall():
        out["documents"] += add_task(con, f"Review {ev} for findings, facts and connections: {title[:120]}", DOC_NEXT, source_evidence=ev, ref=f"DOC-{ev}") is not None
    for fid, ref, issue, ev, upd in con.execute("""SELECT id, ref, issue, source_evidence, COALESCE(updated,'') FROM findings f WHERE status IN ('tip','supported')
                                                   OR (status='open' AND EXISTS (SELECT 1 FROM finding_support s WHERE s.finding_id=f.id))""").fetchall():
        problems = finding_problems(con, fid, ev, upd)
        if problems:
            out["findings"] += add_task(con, f"Re-check finding {ref}: {issue[:120]}", "Problems found: " + "; ".join(problems) + ". Say whether the finding still holds, and what would change it.", source_evidence=ev, ref=f"CLM-{ref}") is not None
    return out

def finding_problems(con, finding_id, source_evidence, updated):
    """Why a finding may no longer hold: a cited evidence item that does not exist, or a finding it rests on that changed or was cleared after it was written."""
    out = []
    for ev in re.findall(r"EV-\d{4}", source_evidence or ""):
        if con.execute("SELECT 1 FROM evidence WHERE ev_id=?", (ev,)).fetchone() is None:
            out.append(f"{ev} is not in the case")
    for status, upd in con.execute("SELECT o.status, COALESCE(o.updated,'') FROM finding_support s JOIN findings o ON o.id=s.rests_on WHERE s.finding_id=?", (finding_id,)).fetchall():
        if status in ("cleared", "retracted"):
            out.append(f"a finding it rests on is now {status}")
        elif upd and updated and upd > updated:
            out.append("a finding it rests on changed after this one was written")
    return sorted(set(out))

def _county_records(con, ev_ids):
    """What the county tax roll says about the street addresses written in these evidence items (their whole text, not just the part the AI is shown; empty when no roll has
    been indexed): the owner, mailing address and last sale of each parcel."""
    try:
        from . import parcels
        text = "\n".join(r[0] for ev in ev_ids for r in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role='text' AND text_md!='' ORDER BY path", (ev,)))[:400000]
        row = con.execute("PRAGMA database_list").fetchone()
        return parcels.context_for(Path(row[2]).parent.parent, text) if row and row[2] else []
    except Exception:
        return []

TEXT_LIMIT = 30000          # characters of one document's text the AI is given; a longer text is cut and the cut is stated

def evidence_text(con, ev_ids, limit=TEXT_LIMIT):
    """What the AI sees of an evidence item: its summary and its extracted text, up to `limit` characters. When the text is longer, `text_note` says
    how much was given, so a write-up never mistakes the cut for the end of the document (or the document for an incomplete one)."""
    out = []
    for ev in ev_ids[:3]:
        r = con.execute("SELECT title, source_location, content_md FROM evidence WHERE ev_id=?", (ev,)).fetchone()
        if not r:
            continue
        txt = "\n".join(x[0] for x in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND role IN ('text','original') AND COALESCE(text_md,'')!='' ORDER BY role DESC, path", (ev,)))
        item = {"ev_id": ev, "title": r[0], "source": r[1], "summary": r[2][:2000], "text": txt[:limit]}
        item["text_note"] = (f"The stored text is {len(txt):,} characters; only the first {limit:,} are given here. The rest IS in the case: never say the document is cut off, "
                             "incomplete or missing pages because of this: read the rest with the case_query tool (evidence <id> --offset N) when it matters." if len(txt) > limit else
                             f"This is the complete stored text ({len(txt):,} characters).")
        out.append(item)
    return out

def _rules_brief(con):
    """The case's active handling rules, short: what the AI must respect in a write-up and in what it proposes."""
    out = []
    for kind, ttype, tid, label, note in con.execute("SELECT kind, target_type, target_id, label, substr(note,1,240) FROM case_rules WHERE active=1 ORDER BY kind"):
        what = tid
        if ttype == "entity":
            what = (con.execute("SELECT name FROM entities WHERE id=?", (tid,)).fetchone() or [tid])[0]
        elif ttype == "link":
            r = con.execute("SELECT a.name, l.kind, b.name FROM links l JOIN entities a ON a.id=l.a_entity_id JOIN entities b ON b.id=l.b_entity_id WHERE l.id=?", (tid,)).fetchone()
            what = f"{r[0]} / {r[1]} / {r[2]}" if r else tid
        elif kind == "withhold_term":
            what = "(a withheld word: never repeat names or numbers the text marks [withheld])"
        out.append(f"{kind} on {ttype} {what}: {label}. {note}".strip())
    dead = [r[0] for r in con.execute("SELECT DISTINCT e.name FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.field='date_of_death'")]
    if dead:
        out.append("deceased (propose nothing new about them): " + ", ".join(dead))
    return out

def context(con, row):
    """What the AI is shown about one task: the action, its recent history, and the facts on its subject (capped)."""
    a = dict(zip(("id", "ref", "kind", "title", "status", "status_text", "next_step", "source_evidence", "subject_entity_id"), row))
    a["events"] = [dict(zip(("date", "kind", "summary"), r)) for r in con.execute("SELECT event_date, kind, summary FROM action_events WHERE action_id=? ORDER BY event_date DESC, rowid DESC LIMIT 10", (a["id"],))]
    # what the investigator wrote on this item (oldest first, capped): direction and corrections the AI must take into account
    a["investigator_comments"] = [{"date": r[0], "author": r[1], "text": r[2][:1500]} for r in reversed(con.execute(
        "SELECT created, author, body FROM comments WHERE target_type='action' AND target_id=? AND kind='human' ORDER BY created DESC, rowid DESC LIMIT 20", (a["id"],)).fetchall())]
    prev = con.execute("SELECT ai_result FROM actions WHERE id=?", (a["id"],)).fetchone()
    if prev and prev[0] and a["investigator_comments"]:
        a["previous_ai_result"] = prev[0][:4000]                      # shown only when the investigator has replied, so the AI can answer them
    if a["subject_entity_id"]:
        name = con.execute("SELECT name, type FROM entities WHERE id=?", (a["subject_entity_id"],)).fetchone()
        a["subject"] = {"name": name[0], "type": name[1]} if name else None
        from . import casequery
        rec = casequery.entity(con, a["subject_entity_id"], fact_cap=150)       # everything the case holds on the record, not just a few facts
        a["subject_record"] = {k: rec.get(k) for k in ("aliases", "tags", "description", "case_rules", "deceased", "facts_shown", "connections", "findings", "open_tasks")}
        a["subject_record"]["connections"] = (rec.get("connections") or [])[:120]
        a["subject_facts"] = [{k: f.get(k) for k in ("field", "value", "date", "date_end", "evidence", "related")} for f in (rec.get("facts") or [])]
    del a["subject_entity_id"]
    from . import casequery
    a["case_rules"] = _rules_brief(con)
    from . import synopsis
    a["case_synopsis"] = synopsis.written(synopsis.current(con)["body"])      # the investigator's direction for the whole case ('' when none is written)
    evs = re.findall(r"EV-\d{4}", a["source_evidence"] or "")
    if a["ref"].startswith("CAP-"):
        from . import socialcap as social
        m = re.search(r"https?://\S+", a["title"])
        row = con.execute("PRAGMA database_list").fetchone()
        if m and row and row[2]:
            a["social_capture"] = social.plan(con, Path(row[2]).parent.parent, m.group(0))
    if evs and a["ref"].startswith("DOC-"):                             # a captured social page: its review also reads it as the CAP task used to
        from . import socialcap as social
        w = con.execute("SELECT url FROM web_captures WHERE ev_id=? AND status='filed' ORDER BY captured DESC LIMIT 1", (evs[0],)).fetchone()
        row = con.execute("PRAGMA database_list").fetchone()
        if w and social.platform(w[0]) and row and row[2]:
            a["social_capture"] = social.plan(con, Path(row[2]).parent.parent, w[0])
    if a["ref"].startswith("NAR-") and a.get("subject"):                 # a narrative: everything the case holds on the record
        from . import narrative
        sid = con.execute("SELECT subject_entity_id FROM actions WHERE id=?", (a["id"],)).fetchone()[0]
        a["narrative_context"] = narrative.context(con, sid)
        a.pop("subject_facts", None)
    if evs and a["ref"].startswith(("DOC-", "ID-", "CLM-", "CAP-")):
        a["evidence"] = evidence_text(con, evs)
        a["county_parcel_records"] = _county_records(con, [e["ev_id"] for e in a["evidence"]])
        # what the ingest step already attached to records from this document, so the AI pass can confirm or challenge each match instead of repeating it
        a["recorded_from_this_document"] = [{"entity": r[0], "field": r[1], "value": r[2][:200], "how": r[3]} for r in con.execute(
            """SELECT e.name, f.field, f.value, f.match_basis FROM facts f JOIN entities e ON e.id=f.entity_id
               WHERE f.loaded_from LIKE 'connector:%' AND (f.source_evidence=? OR f.source_evidence LIKE ?) AND f.field!='state_id' ORDER BY e.name LIMIT 40""", (evs[0], evs[0] + ";%"))]
    return casequery.scrub(a, casequery.withheld(con))                     # words the case withholds (victims' names, an SSN) never reach the AI

def comment_added(con, action_id, actor=""):
    """The investigator commented on a task the AI has already written up (or failed): queue it again so the next sweep takes the comment into account.
    The earlier write-up stays visible until the new one replaces it. Tasks classed `human`, not yet worked, or being worked are left alone."""
    cur = con.execute("UPDATE actions SET ai_state='queued', review_state='' WHERE id=? AND ai_class='ai' AND status NOT IN ('complete','on_hold','with_agency') AND ai_state IN ('done','failed')", (action_id,))
    if cur.rowcount == 1:
        from . import triage
        triage.log(con, action_id, "A new comment queued this task for the AI pass again", actor)
    return cur.rowcount == 1

def claim(con, limit=5, refs=None):
    """Take up to `limit` queued tasks (oldest first), mark them working and return their context. Tasks stuck `working` past STALE_MINUTES go back to the queue first.
    `refs`: take only these tasks (refs such as DOC-EV-0514, or task ids), queued or not, in the order given; `limit` does not apply."""
    cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=STALE_MINUTES)).isoformat(timespec="seconds")
    con.execute("UPDATE actions SET ai_state='queued' WHERE ai_state='working' AND COALESCE(ai_at,'')<?", (cutoff,))
    cols = "id, ref, kind, title, status, status_text, next_step, source_evidence, subject_entity_id"
    if refs:
        rows = []
        for x in refs:
            r = con.execute(f"SELECT {cols} FROM actions WHERE ref=? OR id=?", (x, x)).fetchone()
            if r is None:
                raise LookupError(f"no task {x}")
            if r[0] not in {y[0] for y in rows}:
                rows.append(r)
    else:
        rows = con.execute(f"SELECT {cols} FROM actions WHERE ai_state='queued' AND ai_class='ai' AND status NOT IN ('on_hold','with_agency') ORDER BY COALESCE(sent_date,'') DESC, ref LIMIT ?", (limit,)).fetchall()
    out = [context(con, r) for r in rows]
    for r in rows:
        con.execute("UPDATE actions SET ai_state='working', ai_at=? WHERE id=?", (now(), r[0]))
    return out

def submit(con, action_id, result_md, failed=False, proposals=None, cfg=None):
    """Store an AI write-up for a person to review. Never changes status. Returns False when the action is unknown or was not being worked.
    `proposals` (facts and links the AI backs with an exact quote) go through datastore/enrich.py: the verified high-confidence ones are recorded at once and can be
    undone, the rest wait for a person."""
    state = "failed" if failed else "done"
    cur = con.execute("UPDATE actions SET ai_state=?, ai_result=?, ai_at=?, review_state=?, updated=? WHERE id=? AND ai_state='working'",
                      (state, str(result_md)[:20000], now(), "needed", store.today(), action_id))
    if cur.rowcount == 1 and not failed:
        r = con.execute("SELECT ref, subject_entity_id FROM actions WHERE id=?", (action_id,)).fetchone()
        if r[0].startswith("DOC-EV-"):                                   # a whole-item review: the item records when the AI pass last read it
            con.execute("UPDATE evidence SET ai_reviewed=? WHERE ev_id=?", (store.today(), r[0][4:]))
        if r[0].startswith("NAR-") and r[1]:                           # a narrative goes into the record's description at once; rejecting it in Triage takes it out
            from . import narrative
            narrative.apply(con, r[1], result_md, action_id=action_id)
        elif proposals:
            from . import enrich
            enrich.process(con, action_id, proposals, cfg)
    return cur.rowcount == 1

def review(con, action_id, accepted, actor="", comment="", then=""):
    """A person's decision on an AI result. Accepting keeps the write-up in the task's comments (author ai, shown with a robot) so the history reads in order,
    adds the person's own comment when they give one, and logs who accepted it. `then='ai'` hands the task straight back to the AI pass, `then='close'` marks it complete; otherwise it is the
    person's move ("decide the next step"). Rejecting returns the task to `human` (manual) so it is not queued again."""
    r = con.execute("SELECT review_state, ai_result, ai_at FROM actions WHERE id=?", (action_id,)).fetchone()
    if r is None:
        return None
    from . import triage
    if accepted:
        if r[1]:
            con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES (?,?,?,?,?,?,?)", (store.new_id(), "action", action_id, r[1], "ai", store.today(), "ai"))
        if comment.strip():
            con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES (?,?,?,?,?,?,?)", (store.new_id(), "action", action_id, comment.strip()[:8000], actor, store.today(), "human"))
        con.execute("UPDATE actions SET review_state='accepted', updated=? WHERE id=?", (store.today(), action_id))
        triage.log(con, action_id, "Accepted the AI result" + (" with a comment" if comment.strip() else ""), actor)
        if then == "ai":
            hand_off(con, action_id, "ai", actor)
        elif then == "close":
            triage.set_status(con, action_id, "complete", actor, "")
    else:
        con.execute("UPDATE actions SET review_state='rejected', ai_class='human', ai_class_basis='manual', ai_state='', updated=? WHERE id=?", (store.today(), action_id))
        if comment.strip():
            con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES (?,?,?,?,?,?,?)", (store.new_id(), "action", action_id, comment.strip()[:8000], actor, store.today(), "human"))
        from . import enrich, narrative
        undone = [r[0] for r in con.execute("SELECT id FROM ai_enrichments WHERE action_id=? AND status='applied' AND decided_by='ai'", (action_id,)).fetchall()]
        for i in undone:
            enrich.undo(con, i, actor)
        if narrative.withdraw(con, action_id, actor):
            undone.append("narrative")
        triage.log(con, action_id, "Rejected the AI result; now a human task" + (f" ({len(undone)} automatic change{'s' if len(undone) != 1 else ''} undone)" if undone else ""), actor)
    return "accepted" if accepted else "rejected"

def owner(a):
    """Who has the next move on a task: (owner, why). One answer from the task's state, so the list can always say whose turn it is.
    done: complete; ai: queued or being worked by the AI pass; you: an AI result waits for review, or a human task; agency: sent out, waiting on a reply."""
    if a.get("status") == "complete":
        return "done", "complete"
    if a.get("status") == "on_hold":
        return "hold", "on hold: paused until you take it off hold"
    if a.get("status") == "with_agency":
        return "agency", "with an agency: waiting on them until you change the status"
    if a.get("ai_state") in ("queued", "working"):
        return "ai", "the AI pass has it" + (" (working now)" if a["ai_state"] == "working" else " (queued for the next sweep)")
    if a.get("review_state") == "needed":
        return "you", "an AI result is waiting for your review"
    if a.get("phase") == "waiting on agency":
        return "agency", "waiting on the agency's reply"
    if a.get("review_state") == "accepted":
        return "you", "AI result accepted; decide the next step"
    return "you", "a human task" if a.get("ai_class") != "ai" else "your move"

EARLIER = "Earlier AI write-up, not yet reviewed when the task went back to the AI pass:\n\n"

def keep_unreviewed(con, action_id):
    """A write-up still waiting for review is kept as an AI comment before the task is queued again, so the next result cannot replace it unread."""
    r = con.execute("SELECT review_state, ai_result FROM actions WHERE id=?", (action_id,)).fetchone()
    if r and r[0] == "needed" and (r[1] or "").strip():
        con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES (?,?,?,?,?,?,?)",
                    (store.new_id(), "action", action_id, EARLIER + r[1], "ai", store.today(), "ai"))
        return True
    return False

def hand_off(con, action_id, to, actor=""):
    """A person passes a task on. to='ai': queue it for the AI pass again (the write-up so far and every comment go with it; an accepted or rejected result is reopened);
    to='you': take it back as a human task. Sending to the AI pass moves a new task to pending; taking it back never changes the status."""
    if to not in ("ai", "you"):
        raise ValueError("to must be ai or you")
    if to == "ai":
        keep_unreviewed(con, action_id)
        cur = con.execute("UPDATE actions SET ai_class='ai', ai_class_basis='manual', ai_state='queued', review_state='', updated=? WHERE id=? AND status NOT IN ('complete','on_hold','with_agency') AND ai_state NOT IN ('queued','working')", (store.today(), action_id))
    else:
        cur = con.execute("UPDATE actions SET ai_class='human', ai_class_basis='manual', ai_state='', updated=? WHERE id=?", (store.today(), action_id))
    if cur.rowcount == 1:
        from . import triage
        triage.log(con, action_id, "Passed to the AI pass for another look" if to == "ai" else "Taken back as a human task", actor)
        if to == "ai":
            _pending(con, action_id, actor)
    return cur.rowcount == 1

def counts(con):
    q = lambda sql: con.execute(sql).fetchone()[0]
    return {"ai": q("SELECT COUNT(*) FROM actions WHERE ai_class='ai'"), "queued": q("SELECT COUNT(*) FROM actions WHERE ai_state='queued'"),
            "working": q("SELECT COUNT(*) FROM actions WHERE ai_state='working'"), "to_review": q("SELECT COUNT(*) FROM actions WHERE review_state='needed' AND status!='complete'")}
