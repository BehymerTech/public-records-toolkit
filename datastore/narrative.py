"""Narratives: an AI-written account of how one record (a person, business, address or account) ties into the case, kept in its description.

The Generate narrative button on a record queues one task, NAR-<first 8 of the id>, for the AI pass. The task carries what the case holds on the record (facts,
connections with their status, findings, claims, the evidence that cites it). When the AI pass submits, the narrative is put into the record's description as a
marked block:

    [AI narrative 2026-12-15]
    <text>

The page shows the block with the AI icon and that date. Whatever a person wrote above the block is kept. Generating again replaces the earlier AI block,
so a description holds one narrative at most. The task still goes to Triage for review like any AI result: rejecting it there takes the narrative out of the
description again (if nobody has changed it since). Standard library only.
"""
import re
from . import store

MARK = re.compile(r"\n*\[AI narrative (\d{4}-\d{2}-\d{2})\]\n.*\Z", re.S)
MAX_DESC = 4000           # the limit a description has when edited by hand (datastore/edit.py)
MAX_NARRATIVE = 2400

NEXT = ("Write a short narrative (two to four paragraphs, plain prose, at most about 1,800 characters) of how this record ties into the case: who or what it is, "
        "its role, the people and organizations it connects to and how, the dates that matter, and what is still open. Use only the material given in "
        "\"narrative_context\". Cite evidence as (EV-NNNN) after the statement it supports. Say how sure each tie is: a connection with status rumored is a rumor "
        "and must be called one; unverified or name-only matches are unconfirmed and must be called that; self-reported ties are the person's own statement. "
        "Do not include home addresses, full dates of birth (a birth year alone is fine when it helps identify the person), or the names of students, minors or alleged victims. Do not invent anything. "
        "The result_md is the narrative itself, with no headings and no next-step section; propose nothing.")

def ref(entity_id):
    return "NAR-" + entity_id[:8]

def task(con, entity_id):
    """The narrative task of one record, or None."""
    r = con.execute("SELECT id, ref, status, ai_state, review_state FROM actions WHERE loaded_from='ai-queue' AND ref=?", (ref(entity_id),)).fetchone()
    return dict(zip(("id", "ref", "status", "ai_state", "review_state"), r)) if r else None

def split(description):
    """(what a person wrote, the AI narrative or '', its date or '')."""
    d = description or ""
    m = MARK.search(d)
    if not m:
        return d.strip(), "", ""
    body = m.group(0).strip()
    return d[:m.start()].strip(), body.split("\n", 1)[1].strip() if "\n" in body else "", m.group(1)

def send(con, entity_id, note="", actor=""):
    """Queue the record for a narrative. Adds its NAR- task, or queues the existing one again (its earlier write-up and comments go with it). A note becomes the
    investigator's comment, which the AI reads first. Returns {"id", "ref", "state": added | queued | already}. Raises LookupError for an unknown record. The caller commits."""
    from . import aiqueue, triage
    r = con.execute("SELECT name FROM entities WHERE id=?", (entity_id,)).fetchone()
    if r is None:
        raise LookupError("no such entity")
    t = task(con, entity_id)
    if t is None:
        aid = aiqueue.add_task(con, f"Write a narrative of {r[0][:150]}'s ties to the case", NEXT, subject_entity_id=entity_id, ref=ref(entity_id))
        triage.log(con, aid, "Narrative requested from the record's page", actor)
        aiqueue._pending(con, aid, actor)
        state = "added"
    else:
        aid = t["id"]
        if t["ai_state"] in ("queued", "working"):
            state = "already"
        else:
            if t["status"] in ("complete", "on_hold", "with_agency"):
                con.execute("UPDATE actions SET status='new', updated=? WHERE id=?", (store.today(), aid))
                triage.log(con, aid, f"Reopened (was {t['status']}) for a new narrative", actor)
            con.execute("UPDATE actions SET next_step=? WHERE id=?", (NEXT, aid))
            aiqueue.hand_off(con, aid, "ai", actor)
            state = "queued"
    if note.strip():
        con.execute("INSERT INTO comments(id,target_type,target_id,body,author,created,kind) VALUES (?,?,?,?,?,?,?)", (store.new_id(), "action", aid, note.strip()[:8000], actor, store.today(), "human"))
    return {"id": aid, "ref": ref(entity_id), "state": state}

def context(con, entity_id, fact_cap=150):
    """What the AI pass is given to write the narrative from."""
    e = con.execute("SELECT name, type, description, source_evidence FROM entities WHERE id=?", (entity_id,)).fetchone()
    if e is None:
        return {}
    human, _, _ = split(e[2])
    counts = dict(con.execute("SELECT field, COUNT(*) FROM facts WHERE entity_id=? GROUP BY field", (entity_id,)).fetchall())
    # every kind of fact is represented: the per-field share keeps one bulky field (pay lines, sweep rows) from crowding out the rest
    per = max(3, fact_cap // max(1, len(counts)))
    facts = []
    for field in sorted(counts, key=lambda f: counts[f]):
        for r in con.execute("""SELECT f.field, substr(f.value,1,240), substr(f.note,1,200), f.date, f.source_evidence, r.name FROM facts f LEFT JOIN entities r ON r.id=f.related_entity_id
                                WHERE f.entity_id=? AND f.field=? AND f.field NOT IN ('birth_date','address_on_filing') ORDER BY COALESCE(f.date,'') DESC LIMIT ?""", (entity_id, field, per)):
            facts.append({k: v for k, v in zip(("field", "value", "note", "date", "evidence", "related"), r) if v})
    links = [{k: v for k, v in zip(("kind", "status", "basis", "other", "other_type", "direction", "evidence"), r) if v} for r in con.execute(
        """SELECT l.kind, l.status, substr(l.basis,1,300), o.name, o.type, CASE WHEN l.a_entity_id=? THEN 'out' ELSE 'in' END, l.source_evidence
           FROM links l JOIN entities o ON o.id=CASE WHEN l.a_entity_id=? THEN l.b_entity_id ELSE l.a_entity_id END
           WHERE l.a_entity_id=? OR l.b_entity_id=? ORDER BY l.status, o.name LIMIT 120""", (entity_id,) * 4)]
    findings = [dict(zip(("category", "status", "issue", "evidence"), r)) for r in con.execute(
        "SELECT category, status, substr(issue,1,300), source_evidence FROM findings WHERE entity_id=? LIMIT 40", (entity_id,))]
    claims = [dict(zip(("ref", "claim", "status", "evidence"), r)) for r in con.execute(
        "SELECT ref, substr(claim,1,300), status, source_evidence FROM claims WHERE subject_entity_id=? LIMIT 40", (entity_id,))]
    cited = sorted(set(re.findall(r"EV-\d{4}", " ".join([e[3] or ""] + [f.get("evidence", "") for f in facts] + [l.get("evidence", "") for l in links]))))[:80]
    evidence = [dict(zip(("ev_id", "title", "collected"), r)) for r in con.execute(
        f"SELECT ev_id, title, collected FROM evidence WHERE ev_id IN ({','.join('?' * len(cited))}) ORDER BY ev_id", cited)] if cited else []
    aliases = [r[0] for r in con.execute("SELECT alias FROM entity_aliases WHERE entity_id=? LIMIT 20", (entity_id,))]
    tags = [r[0] for r in con.execute("SELECT tag_id FROM entity_tags WHERE entity_id=? AND source!='suppressed' LIMIT 30", (entity_id,))]
    return {"name": e[0], "type": e[1], "description_by_investigator": human, "aliases": aliases, "tags": tags, "fact_counts": counts, "facts": facts,
            "connections": links, "findings": findings, "claims": claims, "evidence_titles": evidence}

def _clean(text):
    t = re.sub(r"\[AI narrative \d{4}-\d{2}-\d{2}\]", "", str(text or "")).strip()
    t = re.sub(r"^#+\s.*\n+", "", t)                                   # a stray heading
    if len(t) > MAX_NARRATIVE:
        cut = t[:MAX_NARRATIVE]
        t = cut[:cut.rfind(". ") + 1] if ". " in cut else cut
    return t

def apply(con, entity_id, text, date=None, actor="ai", action_id=""):
    """Put a narrative into the record's description, replacing an earlier AI block and keeping what a person wrote. Logged in the record's edit history.
    Returns the new description, or None when the text is empty."""
    from . import edit
    t = _clean(text)
    if not t:
        return None
    e = con.execute("SELECT description FROM entities WHERE id=?", (entity_id,)).fetchone()
    if e is None:
        raise LookupError("no such entity")
    human, _, _ = split(e[0])
    block = f"[AI narrative {date or store.today()}]\n"
    room = MAX_DESC - len(human) - len(block) - 2
    if room < 200:
        human = human[:max(0, MAX_DESC - len(block) - 2 - min(len(t), 1200))].rstrip()
        room = MAX_DESC - len(human) - len(block) - 2
    if len(t) > room:
        cut = t[:room]
        t = cut[:cut.rfind(". ") + 1] if ". " in cut else cut
    new = (human + "\n\n" if human else "") + block + t
    con.execute("UPDATE entities SET description=?, updated=? WHERE id=?", (new, store.today(), entity_id))
    edit.log(con, entity_id, "ai_narrative", before=e[0], after=new, task=action_id, by=actor)
    return new

def withdraw(con, action_id, actor=""):
    """The narrative of a rejected NAR- task comes out of the description again, unless the description was changed after it went in. Returns True when removed."""
    from . import edit
    r = con.execute("SELECT subject_entity_id, ai_result FROM actions WHERE id=?", (action_id,)).fetchone()
    if not r or not r[0]:
        return False
    d = con.execute("SELECT description FROM entities WHERE id=?", (r[0],)).fetchone()
    if d is None:
        return False
    human, body, _ = split(d[0])
    if not body or body != _clean(r[1])[:len(body)]:
        return False
    con.execute("UPDATE entities SET description=?, updated=? WHERE id=?", (human, store.today(), r[0]))
    edit.log(con, r[0], "ai_narrative_removed", before=d[0], after=human, task=action_id, by=actor)
    return True
