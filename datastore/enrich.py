"""Changes the AI pass proposes while it works a task: a fact on an entity, or a link between two entities. Standard library only.

The rule that makes this safe: the AI never writes to the case. It names an entity, an evidence item and the EXACT words from that evidence that support the
change; this module checks all of it, and only then records anything.
  applied automatically  only when ALL hold: the AI stated high confidence; the setting allows it (config/ai.yaml, auto_apply: high, the default; "off" keeps everything for review);
                         the entity (or both entities of a link) resolve to exactly one existing record; the evidence item exists; the quote (15+ characters) appears word for word in that
                         evidence's text; the quote contains the fact's value (or the names of the linked entities); the field is on the allowed list; nothing identical is already recorded.
  proposed               any other change that is well formed: kept with the reason it was not applied, for a person to apply or dismiss.
  refused                malformed or unverifiable (quote not found, unknown evidence, unknown field): kept as proposed with the reason, never applied.
Aliases and merges are never proposed this way (they change who someone is). Links made here are always `unverified`: only a person confirms a link.
Everything applied is attributed to the AI pass, written to the task's history, and can be undone."""
import hashlib, json, re
from . import entity_match, store, triage

ALLOWED_FIELDS = ("role", "title", "affiliation", "business_interest", "family_member", "email", "phone", "website", "address_on_filing", "employer", "education", "mention",
                  # dated things a record did or that were done for it, stated in a document (the value is words from the quote; "start" carries the date)
                  "event", "statement", "contract", "vendor_id", "incorporated", "sos_filing", "trademark", "funding", "records_request", "press_coverage",
                  "ethics_position", "ethics_income_source")
MIN_QUOTE = 15
REVIEWED_FIELDS = ("event", "contract")                    # facts a person always approves: what an action meant is a judgment, even when the words are quoted
CONFIDENCE = ("high", "medium", "low")

def squash(s):
    return re.sub(r"[\s ]+", " ", re.sub(r"[‘’“”\"'`]", "", str(s or ""))).strip().lower()

def settings(case_dir):
    """config/ai.yaml: auto_apply (high | off) and fields (the allowed fact fields)."""
    from pathlib import Path
    cfg = {}
    p = Path(case_dir) / "config" / "ai.yaml"
    if p.exists():
        import yaml
        cfg = yaml.safe_load(p.read_text()) or {}
    mode = str(cfg.get("auto_apply", "high")).lower()
    return {"auto_apply": mode if mode in ("high", "off") else "high", "fields": tuple(cfg.get("fields") or ALLOWED_FIELDS)}

SPAN_FIELDS = ("title", "role", "employer", "affiliation")      # held for a time: the AI pass gives when it started and ended, if the evidence says
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

def when(s):
    """A date as the evidence gives it, as YYYY, YYYY-MM or YYYY-MM-DD ('present' for a current one); '' when it cannot be read.
    Takes 2023, 2023-03, 2023-03-01, 3/2023, 3/1/2023, Mar 2023, March 1, 2023, present, current."""
    t = str(s or "").strip().lower().rstrip(".")
    if t in ("present", "current", "now", "to date"):
        return "present"
    y = mo = d = None
    m = re.fullmatch(r"(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?", t)
    if m:
        y, mo, d = m.groups()
    elif (m := re.fullmatch(r"(\d{1,2})/(?:(\d{1,2})/)?(\d{4})", t)):
        mo, d, y = m.groups()
    elif (m := re.fullmatch(r"([a-z]{3})[a-z]*\.?\s+(?:(\d{1,2}),?\s+)?(\d{4})", t)) and m.group(1).title() in MONTHS:
        mo, d, y = str(MONTHS.index(m.group(1).title()) + 1), m.group(2), m.group(3)
    else:
        return ""
    if not (1900 <= int(y) <= 2100) or (mo and not 1 <= int(mo) <= 12) or (d and not 1 <= int(d) <= 31):
        return ""
    return y + (f"-{int(mo):02d}" if mo else "") + (f"-{int(d):02d}" if mo and d else "")

def span_text(start, end):
    """' (Mar 2023 – May 2026)' for a summary line; '' when neither end is known."""
    def f(x):
        if not x:
            return "?"
        if x == "present":
            return "present"
        p = x.split("-")
        return (MONTHS[int(p[1]) - 1] + " " if len(p) > 1 else "") + (str(int(p[2])) + ", " if len(p) > 2 else "") + p[0]
    return f" ({f(start)} – {f(end)})" if start or end else ""

def date_in(text, d):
    """Is a date the AI gave backed by the evidence: its year is written there ('present' or 'current' for a current span)."""
    if d == "present":
        return bool(re.search(r"\b(present|current(ly)?|to date)\b", text or "", re.I))
    return d[:4] in (text or "")

def snippet(text, n):
    """Text cut to at most n characters at a word boundary, ending in "…" when anything was cut (a summary line, never the stored value)."""
    t = " ".join(str(text or "").split())
    if len(t) <= n:
        return t
    cut = t[:n - 1]
    sp = cut.rfind(" ")
    if sp > n // 2:
        cut = cut[:sp]
    return cut.rstrip(" ,;:-–—(") + "…"

_END = '.!?"”’)]'

WRAP = 60     # a line at least this long that breaks without closing punctuation is a soft wrap (emails are wrapped near 72-78), not the end of a sentence

def quote_cuts(text, quote):
    """Whether an exact quote starts and ends partway through a sentence of the evidence text: (cut_before, cut_after). The quote is found
    word for word (spacing and case ignored). A sentence goes on across a line break when the line is long (a wrapped email) and does not close
    with punctuation; a short line (a title, a list item, a signature) is whole. When the quote is not found it is judged on its own."""
    q = " ".join(str(quote or "").split())
    if not q:
        return False, False
    m = re.search(r"\s+".join(re.escape(w) for w in q.split(" ")), text or "", re.I) if text else None
    if m is None:
        return q[0].islower(), q[-1] not in _END
    mark = " \t*_>"
    # after the quote
    cut_after = False
    if q[-1] not in _END:
        rest = text[m.end():]
        line_rest, _, below = rest.partition("\n")
        if line_rest.strip(mark):
            cut_after = True                                                        # the sentence goes on on the same line
        else:
            line = text[:m.end()].rsplit("\n", 1)[-1]
            nxt = below.lstrip(" \t").split("\n", 1)[0].strip(mark)
            cut_after = len(line.strip()) >= WRAP and bool(nxt) and not nxt.startswith(("-", "•", "--"))
    # before the quote
    head = text[:m.start()]
    line_head, _, = head.rsplit("\n", 1)[-1], None
    if line_head.strip(mark):
        cut_before = not line_head.rstrip(mark).endswith(tuple('.!?:;"”'))
    else:
        prev = head.rstrip(" \t").rstrip("\n").rsplit("\n", 1)[-1] if "\n" in head else ""
        p_ = prev.strip(mark)
        cut_before = bool(p_) and len(prev.strip()) >= WRAP and not p_.endswith(tuple('.!?:;"”'))
    return cut_before, cut_after

def evidence_text(con, ev):
    parts = [r[0] for r in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND text_md IS NOT NULL AND text_md!=''", (ev,))]
    r = con.execute("SELECT title, content_md FROM evidence WHERE ev_id=?", (ev,)).fetchone()
    if r is None:
        return None
    return squash("\n".join(parts + [r[0] or "", r[1] or ""]))

def raw_text(con, ev):
    """The evidence text with its line breaks kept (evidence_text squashes them for quote checks; where a quote stops needs the lines)."""
    parts = [r[0] for r in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND text_md IS NOT NULL AND text_md!=''", (ev,))]
    r = con.execute("SELECT title, content_md FROM evidence WHERE ev_id=?", (ev,)).fetchone()
    return "\n".join(parts + ([r[0] or "", r[1] or ""] if r else []))

def resolve(con, ref):
    """(entity_id, '') for one exact match by id or name, else ('', reason)."""
    ref = str(ref or "").strip()
    if not ref:
        return "", "no entity named"
    if con.execute("SELECT 1 FROM entities WHERE id=?", (ref,)).fetchone():
        return ref, ""
    ids = set(store.persons_named(con, ref)) | {r[0] for r in con.execute("SELECT id FROM entities WHERE name=?", (store.norm(ref),))}
    if not ids:                                                     # a business written the way one of its recorded aliases is written ("RCS", "Riverton City Schools")
        from . import entity_match
        qw = entity_match.words(ref)
        ids = {r[0] for r in con.execute("SELECT a.entity_id, a.alias FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type='Business'") if qw and entity_match.words(r[1]) == qw}
    if len(ids) == 1:
        return ids.pop(), ""
    return "", f"{'several records are named' if ids else 'no record is named'} {ref!r}"

def _name(con, eid):
    return con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()[0]

def _name_or_blank(con, eid):
    r = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone() if eid else None
    return r[0] if r else ""

def fill_dates(con, action_id, eid, field, value, ev, start, end, quote=""):
    """Add a start or end date to a fact that is already recorded from the same evidence item and has none. A date it already has is never changed (a
    person may have set it), and a fact from another document is left alone: the dates belong to the document that shows them. Logged on the task."""
    n = 0
    for fid, d, de in con.execute("SELECT id, date, date_end FROM facts WHERE entity_id=? AND field=? AND lower(value)=lower(?) AND source_evidence=?",
                                  (eid, field, store.norm(value), ev)).fetchall():
        new_d = d or (start or None)
        new_de = de or (end or None) if field in SPAN_FIELDS else de
        if (new_d, new_de) != (d, de):
            con.execute("UPDATE facts SET date=?, date_end=? WHERE id=?", (new_d, new_de, fid))
            triage.log(con, action_id, f"Dates added: {_name(con, eid)}: {field} = {value}{span_text(new_d, new_de) if field in SPAN_FIELDS else f' ({new_d})'} ({ev}: “{quote[:120]}”)", "ai")
            n += 1
    return n

def _fact_exists(con, eid, field, value):
    return con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field=? AND lower(value)=lower(?)", (eid, field, store.norm(value))).fetchone() is not None

def _link_exists(con, a, b, kind):
    return con.execute("SELECT 1 FROM links WHERE ((a_entity_id=? AND b_entity_id=?) OR (a_entity_id=? AND b_entity_id=?)) AND lower(kind)=lower(?)", (a, b, b, a, kind)).fetchone() is not None

def proposal_key(kind, p):
    """What a proposed change IS, apart from where it came from: a fact is (record, field, value), a link is (the two records in either order, label)."""
    if kind == "fact":
        return ("fact", p.get("entity"), str(p.get("field", "")).lower(), str(p.get("value", "")).strip().lower())
    if kind == "finding":
        return ("finding", p.get("entity"), re.sub(r"\W+", " ", str(p.get("issue", "")).lower()).strip())
    return ("link", frozenset((p.get("a"), p.get("b"))), str(p.get("kind", "")).strip().lower())

def twin(con, kind, payload, not_action=None, evidence=None):
    """The id of a change already waiting (on any task, or any other task than `not_action`) that says the same thing, or None. A change already recorded is caught by the callers' own checks.
    One finding is put in front of a reviewer once, whichever pass or workflow found it."""
    want = proposal_key(kind, payload)
    for i, a, pl in con.execute("SELECT id, action_id, payload FROM ai_enrichments WHERE kind=? AND status='proposed'", (kind,)):
        if not_action and a == not_action:
            continue
        if evidence is not None and con.execute("SELECT evidence FROM ai_enrichments WHERE id=?", (i,)).fetchone()[0] != evidence:
            continue                                                          # the same finding from a different document is corroboration, not a repeat
        try:
            if proposal_key(kind, json.loads(pl)) == want:
                return i
        except ValueError:
            continue
    return None

def also_found(con, enrich_id, ev, where=""):
    """Note on the waiting change that the same finding turned up again, in another record or task (corroboration), without showing it twice."""
    r = con.execute("SELECT reason FROM ai_enrichments WHERE id=?", (enrich_id,)).fetchone()
    tag = f"also found in {ev}" + (f" ({where})" if where else "")
    if r is not None and tag not in r[0]:
        con.execute("UPDATE ai_enrichments SET reason=? WHERE id=?", ((r[0] + "; " if r[0] else "") + tag, enrich_id))

def rule_block(con, kind, payload, quote=""):
    """Why the case's rules forbid this change, or ''. A record with a date_of_death gets no new facts, connections or findings (the investigator's rule:
    they do not help the case); a change that would store a word the case withholds (a victim's name, an SSN) is never made."""
    ends = [payload.get("entity")] if kind in ("fact", "finding") else [payload.get("a"), payload.get("b")]
    for e in ends:
        if e and con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='date_of_death'", (e,)).fetchone():
            return f"{_name(con, e)} is deceased: the case adds nothing new about deceased people"
    blob = " ".join(str(payload.get(k, "")) for k in ("value", "issue", "detail", "kind", "entity_name", "a_name", "b_name")).lower()
    for (t,) in con.execute("SELECT target_id FROM case_rules WHERE kind='withhold_term' AND active=1"):
        if t and t.lower() in blob:
            return "it would store a word the case withholds"
    return ""

def process(con, action_id, proposals, cfg=None, actor="ai"):
    """Check every proposal from one AI write-up; apply the verified high-confidence ones when allowed. Returns counts {applied, proposed, skipped}."""
    cfg = cfg or {"auto_apply": "high", "fields": ALLOWED_FIELDS}
    out = {"applied": 0, "proposed": 0, "skipped": 0}
    ref = (con.execute("SELECT ref FROM actions WHERE id=?", (action_id,)).fetchone() or ["?"])[0]
    for p in (proposals or [])[:20]:
        if not isinstance(p, dict) or p.get("type") not in ("fact", "link", "finding"):
            out["skipped"] += 1; continue
        conf = str(p.get("confidence", "low")).lower()
        conf = conf if conf in CONFIDENCE else "low"
        ev, quote = str(p.get("evidence", "")).strip().upper(), str(p.get("quote", "")).strip()
        problems, payload, summary, notes = [], {}, "", []
        text = evidence_text(con, ev) if re.fullmatch(r"EV-\d{4}", ev) else None
        if text is None:
            problems.append("the evidence item does not exist")
        elif len(quote) < MIN_QUOTE:
            problems.append("no supporting quote given")
        elif squash(quote) not in text:
            problems.append("the quote does not appear word for word in that evidence")
        if p["type"] == "fact":
            eid, why = resolve(con, p.get("entity"))
            field, value = str(p.get("field", "")).strip().lower(), store.norm(str(p.get("value", "")))
            if why: problems.append(why)
            if field not in cfg["fields"]: problems.append(f"{field or 'this field'} is not a field the AI pass may add")
            if not value: problems.append("no value given")
            if eid and value and squash(value) not in squash(quote):
                problems.append("the value is not in the quote")
            if field in ("event", "contract") and value and len(value.split()) < 4:   # "$22.00 per" or "voted no" says nothing on the record: a few words that say what happened
                problems.append(f"an {field}'s value must say what happened in at least four words from the quote")
            if field == "statement" and value and text is not None:                # someone's own words are kept whole: the full quote, not a phrase lifted from a sentence
                if squash(value) != squash(quote):
                    problems.append("a statement's value must be the whole quote")
                elif any(quote_cuts(raw_text(con, ev), quote)):
                    problems.append("a statement must be whole sentences: the quote starts or stops partway through one")
            # when: a title, role, employer or affiliation carries its start and end ("present" if current) when the evidence states them; a date the evidence
            # does not show is left off and the note says so. Other facts keep one date.
            start = when(p.get("start") or p.get("date"))
            end = when(p.get("end")) if field in SPAN_FIELDS else ""
            start = "" if start == "present" else start
            for k, d in (("start", start), ("end", end)):
                if d and text is not None and not date_in(text, d):
                    notes.append(f"{k} date {d} left off: not in the evidence")
                    start, end = ("", end) if k == "start" else (start, "")
            if eid and field and value and _fact_exists(con, eid, field, value):
                if (start or end) and not problems and conf != "low":       # already recorded: a re-run may only fill in the dates it lacks, on the fact from THIS document
                    fill_dates(con, action_id, eid, field, value, ev, start, end, quote)
                out["skipped"] += 1; continue
            payload = {"entity": eid, "field": field, "value": value, "date": start, "entity_name": str(p.get("entity") or "")[:200]}
            if end:
                payload["date_end"] = end
            summary = f"Add to {_name(con, eid) if eid else p.get('entity')}: {field} = {value}" + (span_text(start, end) if field in SPAN_FIELDS else f" ({start})" if start else "")
        elif p["type"] == "finding":
            # a finding for the register (what the investigator would write up): who it is about (optional), a short category, the issue, the detail. It is always recorded as open.
            eid, why = resolve(con, p.get("entity")) if p.get("entity") else (None, "")
            issue, detail = store.norm(str(p.get("issue", "")))[:500], store.norm(str(p.get("detail", "")))[:4000]
            cat = re.sub(r"[^a-z0-9]+", "-", str(p.get("category") or "note").lower()).strip("-")[:40] or "note"
            if why: problems.append(why)
            if len(issue) < 10: problems.append("no issue stated")
            payload = {"entity": eid, "category": cat, "issue": issue, "detail": detail, "entity_name": str(p.get("entity") or "")[:200]}
            summary = f"Finding ({cat})" + (f" on {_name(con, eid)}" if eid else "") + f": {snippet(issue, 160)}"
        else:
            a, wa = resolve(con, p.get("from")); b, wb = resolve(con, p.get("to"))
            kind = store.norm(str(p.get("kind", "")))[:80]
            for w in (wa, wb):
                if w: problems.append(w)
            if a and a == b: problems.append("both ends are the same record")
            if not kind: problems.append("no link label given")
            if a and b and kind and _link_exists(con, a, b, kind):
                out["skipped"] += 1; continue
            if a and b:
                for e in (a, b):
                    n = squash(_name(con, e))
                    if n and n not in squash(quote) and n.split()[-1] not in squash(quote):
                        problems.append(f"{_name(con, e)} is not named in the quote")
            payload = {"a": a, "b": b, "kind": kind, "a_name": str(p.get("from") or "")[:200], "b_name": str(p.get("to") or "")[:200]}
            summary = f"Link {_name(con, a) if a else p.get('from')} and {_name(con, b) if b else p.get('to')}: {kind}"
        from . import identity                                              # a name is not identity: an address or middle name in the quote can show someone else
        for e in ([payload.get("entity")] if p["type"] in ("fact", "finding") else [payload.get("a"), payload.get("b")]):
            why = identity.check_record(con, e, f"{quote} {payload.get('value', '')}") if e else ""
            if why:
                problems.append(f"probably a different person with the same name: {why}"); conf = "low"
        blocked = rule_block(con, p["type"], payload, quote)                # the case's standing rules: nothing new about the dead, no withheld words
        if blocked:
            out["skipped"] += 1; out.setdefault("blocked", []).append(f"{summary[:120]}: {blocked}"); continue
        other = twin(con, p["type"], payload, not_action=action_id, evidence=ev if text is not None else ev[:20])       # (the same finding from another document on THIS task stays: a second source is corroboration)
        if other:                                                           # the same finding is already waiting on another task: shown once, with a note
            also_found(con, other, ev if text is not None else ev[:20], ref)
            out["skipped"] += 1; continue
        if con.execute("SELECT 1 FROM ai_enrichments WHERE action_id=? AND kind=? AND payload=? AND evidence=? AND quote=? AND status IN ('proposed','applied')", (action_id, p["type"], json.dumps(payload), ev if text is not None else ev[:20], quote[:600])).fetchone():
            out["skipped"] += 1; continue                                   # the same change is already waiting or recorded for this task (a re-run proposes it again)
        eid_ = store.new_id()
        reviewed_field = p["type"] == "fact" and str(p.get("field", "")).strip().lower() in REVIEWED_FIELDS
        auto = not problems and conf == "high" and cfg["auto_apply"] == "high" and p["type"] != "finding" and not reviewed_field
        reason = "; ".join(problems) if problems else ("" if auto else ("findings are always approved by a person" if p["type"] == "finding" else
                 "events and contracts are always approved by a person" if reviewed_field and conf == "high" else "automatic changes are off" if conf == "high" else f"stated {conf} confidence"))
        reason = "; ".join(x for x in [reason] + notes if x)               # (a date left off is said, whether or not the change waits)
        con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,reason,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (eid_, action_id, p["type"], json.dumps(payload), snippet(summary, 300), conf, ev if text is not None else ev[:20], quote[:600], "proposed", reason, store.today()))
        if auto:
            apply(con, eid_, actor, auto=True)
            out["applied"] += 1
        else:
            out["proposed"] += 1
    return out

ORG_WORDS = re.compile(r"\b(llc|inc|ltd|corp|co|club|band|creatives|schools?|sd|isd|csd|usd|district|board|university|college|church|foundation|association|center|group|company|department|district|office|academy|studios?|llp|lp)\b", re.I)

def missing_slots(kind, payload, summary="", reason="", con=None):
    """[{slot, name, guess}] for the ends of a change that name no record yet. New proposals carry the names they were given; older ones are read back from the
    review reason ("no record is named 'X'") and the summary."""
    p = payload if isinstance(payload, dict) else json.loads(payload or "{}")
    named = re.findall(r"no record is named '([^']+)'", reason or "")
    out = []
    guess = lambda n: "Business" if ORG_WORDS.search(n) else "Person"
    if kind == "finding":
        return []                                                         # a finding about no record in particular is fine; one naming a record the case lacks is left unlinked
    if kind == "fact":
        if not p.get("entity"):
            n = p.get("entity_name") or (named[0] if named else "")
            m = re.match(r"Add to (.+?): ", summary or "")
            n = n or (m.group(1) if m else "")
            if n: out.append({"slot": "entity", "name": n, "guess": guess(n)})
    else:
        m = re.match(r"Link (.+?) and (.+?): ", summary or "")
        for slot, idx in (("a", 1), ("b", 2)):
            if not p.get(slot):
                n = p.get(slot + "_name") or next((x for x in named if m and x == m.group(idx)), "") or (m.group(idx) if m and m.group(idx) in named else "")
                if n: out.append({"slot": slot, "name": n, "guess": guess(n)})
    if con is not None:                                              # the records these names probably mean (a different legal ending, a small spelling difference)
        for m in out:
            m["matches"] = entity_match.find(con, m["name"], limit=6)
            if m["matches"] and m["matches"][0]["score"] >= 0.9:
                m["guess"] = "use:" + m["matches"][0]["id"]
    return out

def _already(con, enrich_id, action_id, summary, actor):
    """The change is already in the case: close it as dismissed with that reason. Returns (True, 'already recorded') so a caller can tell it from a new record."""
    con.execute("UPDATE ai_enrichments SET status='dismissed', decided_by=?, reason='already recorded: nothing added' WHERE id=?", (actor or "ai", enrich_id))
    triage.log(con, action_id, "Not added, already recorded: " + summary, actor or "ai")
    return True, "already recorded"

def apply(con, enrich_id, actor="", auto=False, create=None, use=None):
    """Record a proposed change (after checking it again). Returns (True, '') or (False, why)."""
    r = con.execute("SELECT action_id, kind, payload, summary, evidence, quote, status FROM ai_enrichments WHERE id=?", (enrich_id,)).fetchone()
    if r is None:
        return False, "no such change"
    action_id, kind, payload, summary, ev, quote, status = r
    if status != "proposed":
        return False, f"it is already {status}"
    p = json.loads(payload)
    # Look again at what the case holds now: the change may have been recorded since it was proposed (by a connector, by hand, or by another task's proposal).
    # A fact the same record already carries from the SAME evidence item is a repeat and is not added again; the same value from a different evidence item is kept,
    # because a second source is corroboration. A link between the same two records with the same label is always a repeat.
    if kind == "fact" and p.get("entity") and con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field=? AND lower(value)=lower(?) AND source_evidence=?", (p["entity"], p.get("field", ""), store.norm(str(p.get("value", ""))), ev)).fetchone():
        return _already(con, enrich_id, action_id, summary, actor)
    if kind == "link" and p.get("a") and p.get("b") and _link_exists(con, p["a"], p["b"], p.get("kind", "")):
        return _already(con, enrich_id, action_id, summary, actor)
    # An end that names no record yet can be created here, by a person who says what it is (never automatically): the record is made the normal way
    # (a business or address reused by exact name, a person by name) and the change then goes ahead.
    row_reason = con.execute("SELECT reason FROM ai_enrichments WHERE id=?", (enrich_id,)).fetchone()[0]
    for m in missing_slots(kind, p, summary, row_reason):                # (no matches needed here: the person has chosen)
        chosen = (use or {}).get(m["slot"])
        if chosen:                                                  # a person picked an existing record that the name probably means
            hit = con.execute("SELECT id, name FROM entities WHERE id=?", (chosen,)).fetchone()
            if hit is None:
                return False, f"the record chosen for {m['name']!r} no longer exists"
            p[m["slot"]] = hit[0]
            triage.log(con, action_id, f"Used existing record {hit[1]!r} for {m['name']!r}", actor)
            continue
        t = (create or {}).get(m["slot"])
        if t not in ("Business", "Person", "Address"):
            return False, f"{m['name']!r} is not a record yet: choose an existing record it means, or what it is (business, person or address) to create it"
        p[m["slot"]] = store.person(con, m["name"], evidence=ev)[0] if t == "Person" else store.named(con, t, m["name"], evidence=ev)
        triage.log(con, action_id, f"Created {t.lower()} record: {m['name']}", actor)
    ref = (con.execute("SELECT ref FROM actions WHERE id=?", (action_id,)).fetchone() or ["?"])[0]
    note = f"Added by the AI pass on task {ref}: “{quote[:200]}”"
    if kind == "finding":
        if not p.get("issue"):
            return False, "it is not complete enough to record"
        evrow = con.execute("SELECT tier FROM evidence WHERE ev_id=?", (ev,)).fetchone() or ("",)
        new_id = store.new_id()
        ref_ = "AI-" + hashlib.sha1(f"{ev}|{p.get('entity')}|{p['issue']}".encode()).hexdigest()[:10]
        con.execute("INSERT INTO findings(id,entity_id,category,status,role,issue,detail,notified,source_evidence,tier,record_ref,updated,loaded_from) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (new_id, p.get("entity") or None, p.get("category") or "note", "open", "", p["issue"], (p.get("detail") or "") + (f"\n\nSupporting words in {ev}: “{quote[:400]}”"), "", ev, evrow[0] or "", ref_, store.today(), "ai-pass"))
    elif kind == "fact":
        if not p.get("entity") or not p.get("field") or not p.get("value"):
            return False, "it is not complete enough to record"
        evrow = con.execute("SELECT tier, source_location FROM evidence WHERE ev_id=?", (ev,)).fetchone() or ("", "")
        # the normal fact path: the evidence id, its source address and tier travel with the fact, and the record reference ties it to this document
        store.add_fact(con, p["entity"], p["field"], p["value"], note=note, date=p.get("date") or None, date_end=p.get("date_end") or None, evidence=ev, url=evrow[1] if str(evrow[1]).startswith(("http://", "https://")) else "",
                       tier=evrow[0] or "", record_ref=f"{ev}:ai", match_basis="ai-verified-quote", loaded_from="ai-pass")
        row = con.execute("SELECT id FROM facts WHERE entity_id=? AND field=? AND value=? AND loaded_from='ai-pass' ORDER BY rowid DESC LIMIT 1", (p["entity"], p["field"], p["value"])).fetchone()
        new_id = row[0] if row else ""
    else:
        if not p.get("a") or not p.get("b"):
            return False, "it is not complete enough to record"
        new_id = store.new_id()
        con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,source_evidence,note,created) VALUES (?,?,?,?,?,?,?,?,?)",
                    (new_id, p["a"], p["b"], p["kind"], "unverified", f"“{quote[:300]}” ({ev})", ev, "Added by the AI pass; not yet confirmed by a person", store.today()))
    kept = "; ".join(x for x in (con.execute("SELECT reason FROM ai_enrichments WHERE id=?", (enrich_id,)).fetchone()[0] or "").split("; ") if " left off: " in x)   # (a date left off stays said)
    done = "applied automatically: high confidence, quote verified in the evidence" if auto else "applied by a person"
    con.execute("UPDATE ai_enrichments SET status='applied', applied_id=?, decided_by=?, reason=? WHERE id=?", (new_id, "ai" if auto else actor, done + ("; " + kept if kept else ""), enrich_id))
    triage.log(con, action_id, ("Applied automatically: " if auto else "Applied: ") + summary, "ai" if auto else actor)
    return True, ""

def undo(con, enrich_id, actor=""):
    r = con.execute("SELECT action_id, kind, summary, status, applied_id FROM ai_enrichments WHERE id=?", (enrich_id,)).fetchone()
    if r is None or r[3] != "applied":
        return False
    if r[1] == "finding":
        if con.execute("SELECT 1 FROM claim_findings WHERE finding_id=?", (r[4],)).fetchone():
            return False                                                  # a claim now rests on it: not removed from under the claim
        con.execute("DELETE FROM finding_history WHERE finding_id=?", (r[4],))
        con.execute("DELETE FROM findings WHERE id=?", (r[4],))
    elif r[1] == "fact":
        con.execute("DELETE FROM facts WHERE id=?", (r[4],))
    else:
        con.execute("DELETE FROM links WHERE id=?", (r[4],))
    con.execute("UPDATE ai_enrichments SET status='undone', decided_by=? WHERE id=?", (actor, enrich_id))
    triage.log(con, r[0], "Undone: " + r[2], actor)
    return True

def dismiss(con, enrich_id, actor=""):
    r = con.execute("SELECT action_id, summary, status FROM ai_enrichments WHERE id=?", (enrich_id,)).fetchone()
    if r is None or r[2] != "proposed":
        return False
    con.execute("UPDATE ai_enrichments SET status='dismissed', decided_by=? WHERE id=?", (actor, enrich_id))
    triage.log(con, r[0], "Dismissed: " + r[1], actor)
    return True

def for_actions(con, ids):
    """{action_id: [change dicts]} for the Triage list."""
    if not ids:
        return {}
    out, texts = {}, {}
    q = ",".join("?" * len(ids))
    for r in con.execute(f"SELECT id,action_id,kind,summary,confidence,evidence,quote,status,reason,decided_by,payload FROM ai_enrichments WHERE action_id IN ({q}) ORDER BY created, rowid", list(ids)):
        d = dict(zip(("id", "action_id", "kind", "summary", "confidence", "evidence", "quote", "status", "reason", "decided_by"), r))
        d["missing"] = missing_slots(r[2], r[10], r[3], r[8], con) if r[7] == "proposed" else []        # ends that name no record yet: the person can create them when approving
        try:
            pl = json.loads(r[10] or "{}")
        except ValueError:
            pl = {}
        d["note"] = pl.get("note", "")                                     # context a person added to the change (who printed the words, what a screenshot cuts off)
        if r[2] == "finding":                                              # the finding in full (the summary line is cut to fit a log)
            d["issue"], d["detail"], d["category"] = pl.get("issue", ""), pl.get("detail", ""), pl.get("category", "")
            d["about"] = _name(con, pl["entity"]) if pl.get("entity") else ""
        elif r[2] == "fact":                                               # the parts of the change, so the page can show who, what and when apart
            d["about"] = _name_or_blank(con, pl.get("entity")) or pl.get("entity_name", "")
            d["field"], d["value"] = pl.get("field", ""), pl.get("value", "")
            d["when"] = (span_text(pl.get("date", ""), pl.get("date_end", "")).strip(" ()") if pl.get("field") in SPAN_FIELDS else pl.get("date", ""))
        elif r[2] == "link":
            d["from_name"] = _name_or_blank(con, pl.get("a")) or pl.get("a_name", "")
            d["to_name"] = _name_or_blank(con, pl.get("b")) or pl.get("b_name", "")
            d["link_kind"] = pl.get("kind", "")
        if r[6]:                                                           # does the quote start or stop partway through a sentence: shown with "…"
            if r[5] not in texts:
                texts[r[5]] = raw_text(con, r[5]) if r[5] else ""
            d["quote_cut"] = list(quote_cuts(texts[r[5]], r[6]))
        out.setdefault(r[1], []).append(d)
    return out

def bulk(con, ids, action, actor=""):
    """Apply or dismiss many proposed changes (or undo applied ones). Returns {done, skipped:[summary...]}; a change that no longer checks out is skipped, never forced."""
    done, skipped = 0, []
    for i in ids:
        r = con.execute("SELECT summary FROM ai_enrichments WHERE id=?", (i,)).fetchone()
        if r is None:
            continue
        if action == "apply":
            ok, why = apply(con, i, actor)
            if ok and why == "already recorded":
                skipped.append(f"{r[0]} (already recorded)"); continue
        elif action == "dismiss":
            ok, why = dismiss(con, i, actor), "not waiting for a decision"
        else:
            ok, why = undo(con, i, actor), "not recorded"
        if ok: done += 1
        else: skipped.append(f"{r[0]} ({why})")
    return {"done": done, "skipped": skipped}

def verified_proposed(con, action_ids=None):
    """Ids of proposed changes that passed every check and wait only for a person's approval (their only reason is the AI's stated confidence or the automatic setting)."""
    q = "SELECT id FROM ai_enrichments WHERE status='proposed' AND (reason IN ('stated medium confidence','stated low confidence','automatic changes are off','findings are always approved by a person'))"
    args = []
    if action_ids:
        q += f" AND action_id IN ({','.join('?' * len(action_ids))})"; args = list(action_ids)
    return [r[0] for r in con.execute(q + " ORDER BY created, rowid", args)]
