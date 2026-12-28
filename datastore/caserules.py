"""Case rules: the investigator's standing handling rules for particular records, kept in the case and enforced when anything leaves it.

    internal_only    the record never leaves the case (a voter-file extract, a list naming students). A share or packet holding it is refused.
    counsel_first    leaves only after a person records that counsel cleared it (a possibly sealed court record). The sign-off is logged with the share.
    ask_first        leaves only after a person records that the decision-maker agreed (a lead the investigator wants asked about first).
    rumor            may leave, but is labelled as a rumor wherever it appears.
    withhold_term    the words are replaced with [withheld] in every text that leaves; an original file whose text holds them is held back.
    withhold_field   facts of this field never leave (birth_date).
    reference_only   an evidence item that may be cited but whose files never leave: a share lists it (title, source, date, hashes) so the
                     recipient can find the record at its source, and holds its originals back (a public record whose copy here holds private details).
On a fact field, counsel_first and ask_first mean: facts of that field are left out of anything that leaves the case unless a person records the
approval (home_address: kept in the case for the work, shared only when someone decides it is relevant). The approval is logged and printed.

A rule names its target: an entity (it covers the entity's facts too), an evidence item, a link, a finding, a data table, a term or a fact field.
Rules are data, not code: nothing case-specific is in the toolkit. check() is the one place that decides; the share page and the packet both call it.
Standard library only."""
import re
from . import store

KINDS = ("internal_only", "counsel_first", "ask_first", "rumor", "withhold_term", "withhold_field", "reference_only")
TARGETS = ("entity", "evidence", "link", "finding", "table", "term", "field")
SIGNOFF = ("counsel_first", "ask_first")
TEXT = {"internal_only": "internal only: never leaves the case", "counsel_first": "check with counsel before it leaves the case",
        "ask_first": "ask before it leaves the case", "rumor": "a rumor: label it as one wherever it appears",
        "withhold_term": "withheld from anything that leaves the case", "withhold_field": "this kind of fact never leaves the case",
        "reference_only": "may be cited; its files stay in the case"}
WITHHELD = "[withheld]"

def _log(con, rule_id, what, detail="", actor=""):
    con.execute("INSERT INTO case_rule_log(rule_id,at,what,detail,actor) VALUES (?,?,?,?,?)", (rule_id, _now(), what, detail[:2000], actor or ""))

def _now():
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

def _target_exists(con, ttype, tid):
    q = {"entity": "SELECT 1 FROM entities WHERE id=?", "evidence": "SELECT 1 FROM evidence WHERE ev_id=?", "link": "SELECT 1 FROM links WHERE id=?",
         "finding": "SELECT 1 FROM findings WHERE id=?", "table": "SELECT 1 FROM data_tables WHERE name=?"}.get(ttype)
    return True if q is None else con.execute(q, (tid,)).fetchone() is not None

def _validate(con, kind, target_type, target_id, skip_id=None):
    """The checks a rule must pass, on adding it and on changing it. Returns the cleaned target id."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if target_type not in TARGETS:
        raise ValueError(f"target must be one of {', '.join(TARGETS)}")
    target_id = " ".join(str(target_id or "").split())
    if not target_id:
        raise ValueError("name what the rule is about")
    if kind == "withhold_term" and target_type != "term":
        raise ValueError("a withheld term is a term: choose target 'term'")
    if kind == "withhold_field" and target_type != "field":
        raise ValueError("a withheld field is a fact field: choose target 'field'")
    if target_type == "term" and (kind != "withhold_term" or len(target_id) < 3):
        raise ValueError("a term rule withholds words of at least three letters")
    if kind == "reference_only" and target_type != "evidence":
        raise ValueError("a reference-only rule is about an evidence item: choose target 'evidence'")
    if target_type == "field" and kind not in ("withhold_field",) + SIGNOFF:
        raise ValueError("a rule on a kind of fact withholds it, or lets it leave only with a recorded approval (ask first, counsel first)")
    if target_type == "field" and not re.fullmatch(r"[a-z][a-z0-9_]{1,60}", target_id):
        raise ValueError("a fact field is written like home_address")
    if not _target_exists(con, target_type, target_id):
        raise ValueError(f"no {target_type} {target_id} in this case")
    if con.execute("SELECT 1 FROM case_rules WHERE kind=? AND target_type=? AND target_id=? AND active=1 AND id<>?", (kind, target_type, target_id, skip_id or "")).fetchone():
        raise ValueError("that rule is already in force")
    return target_id

def add(con, kind, target_type, target_id, label="", note="", actor=""):
    target_id = _validate(con, kind, target_type, target_id)
    rid = store.new_id()
    con.execute("INSERT INTO case_rules(id,kind,target_type,target_id,label,note,active,created,updated,actor) VALUES (?,?,?,?,?,?,1,?,?,?)",
                (rid, kind, target_type, target_id, label or "", note or "", _now(), _now(), actor or ""))
    _log(con, rid, "created", f"{kind} on {target_type} {target_id}" + (f": {note}" if note else ""), actor)
    return rid

def update(con, rule_id, label=None, note=None, active=None, actor="", kind=None, target_id=None):
    """Change a rule in place: its label and why, its kind (internal only to reference only, say), and for a rule on words or a fact field the words or
    field themselves. What it is about (the record) does not change: turn the rule off and add a new one for that. Every change is logged in its history."""
    r = con.execute("SELECT label, note, active, kind, target_type, target_id FROM case_rules WHERE id=?", (rule_id,)).fetchone()
    if r is None:
        raise ValueError("no such rule")
    if target_id is not None and r[4] not in ("term", "field") and " ".join(str(target_id).split()) != r[5]:
        raise ValueError("a rule on a record keeps its record: turn it off and add a new rule for another one")
    new_kind = kind if kind not in (None, "") else r[3]
    new_target = target_id if target_id not in (None, "") and r[4] in ("term", "field") else r[5]
    if (new_kind, " ".join(str(new_target).split())) != (r[3], r[5]):
        new_target = _validate(con, new_kind, r[4], new_target, skip_id=rule_id)
        con.execute("UPDATE case_rules SET kind=?, target_id=?, updated=? WHERE id=?", (new_kind, new_target, _now(), rule_id))
        what = []
        if new_kind != r[3]:
            what.append(f"rule: {r[3]} -> {new_kind}")
        if new_target != r[5]:
            what.append(f"{r[4]}: {r[5]} -> {new_target}")
        _log(con, rule_id, "changed", "; ".join(what), actor)
    if (label is not None and label != r[0]) or (note is not None and note != r[1]):
        con.execute("UPDATE case_rules SET label=COALESCE(?,label), note=COALESCE(?,note), updated=? WHERE id=?", (label, note, _now(), rule_id))
        _log(con, rule_id, "changed", f"label: {label if label is not None else r[0]}; note: {note if note is not None else r[1]}", actor)
    if active is not None and bool(active) != bool(r[2]):
        con.execute("UPDATE case_rules SET active=?, updated=? WHERE id=?", (1 if active else 0, _now(), rule_id))
        _log(con, rule_id, "on" if active else "off", "", actor)

def rules(con, active_only=True):
    cols = ("id", "kind", "target_type", "target_id", "label", "note", "active", "created", "updated", "actor")
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='case_rules'").fetchone():      # a database opened read-only before the table existed
        return []
    return [dict(zip(cols, r)) for r in con.execute(f"SELECT {','.join(cols)} FROM case_rules" + (" WHERE active=1" if active_only else "") + " ORDER BY created")]

def for_target(con, target_type, target_id):
    """Active rules on one record, for showing it. An entity also shows the rules on links it is part of."""
    out = [r for r in rules(con) if r["target_type"] == target_type and r["target_id"] == target_id]
    if target_type == "entity":
        lids = {x[0] for x in con.execute("SELECT id FROM links WHERE a_entity_id=? OR b_entity_id=?", (target_id, target_id))}
        out += [r | {"via": "link"} for r in rules(con) if r["target_type"] == "link" and r["target_id"] in lids]
    return out

def history(con, rule_id):
    return [dict(zip(("at", "what", "detail", "actor"), r)) for r in con.execute("SELECT at, what, detail, actor FROM case_rule_log WHERE rule_id=? ORDER BY id", (rule_id,))]

def _term_re(terms):
    return re.compile("|".join(r"\b" + re.escape(t) + r"\b" for t in sorted(terms, key=len, reverse=True)), re.I) if terms else None

def redact(text, terms):
    rx = _term_re(terms)
    return (rx.sub(WITHHELD, text or "") if rx else (text or "")), (len(rx.findall(text or "")) if rx else 0)

def check(con, entities=(), evidence=(), links=(), findings=(), tables=(), fields=(), file_texts=None, signoffs=None):
    """What the case rules say about a selection that is about to leave the case.
    file_texts: {ev_id: text of its originals} for the withheld-term check on files. signoffs: {rule_id: note} a person gave.
    fields: the fact fields present in the selection (an approval is asked for only for those).
    Returns {blocked: [..], needs_signoff: [..], signed: [..], may_release: [..], rumor: {(type,id): label}, terms: [..], fields: set, held_files: [ev_id..],
    reference_only: [ev_id..]} (reference_only: items cited without their files).
    Each blocked / needs_signoff / may_release item is {rule_id, kind, target_type, target_id, label, why}. fields = the fact fields to leave out;
    may_release = fact fields left out that a recorded approval would let go (they never stop the share)."""
    signoffs = signoffs or {}
    present = set(fields or ())
    want = {"entity": set(entities), "evidence": set(evidence), "link": set(links), "finding": set(findings), "table": set(tables)}
    # an entity's rules cover a link it is part of only when that link goes too; a link's rules cover nothing else
    out = {"blocked": [], "needs_signoff": [], "signed": [], "may_release": [], "rumor": {}, "terms": [], "fields": set(), "held_files": [], "reference_only": []}
    for r in rules(con):
        t, tid = r["target_type"], r["target_id"]
        if t == "term":
            out["terms"].append(tid); continue
        if t == "field":
            if r["kind"] in SIGNOFF and tid in present:
                item = {"rule_id": r["id"], "kind": r["kind"], "target_type": t, "target_id": tid, "label": r["label"], "why": r["note"] or TEXT[r["kind"]]}
                if str(signoffs.get(r["id"], "")).strip():
                    out["signed"].append(item | {"signoff": str(signoffs[r["id"]]).strip()}); continue
                out["may_release"].append(item)
            out["fields"].add(tid); continue
        if tid not in want.get(t, ()):
            continue
        item = {"rule_id": r["id"], "kind": r["kind"], "target_type": t, "target_id": tid, "label": r["label"], "why": r["note"] or TEXT[r["kind"]]}
        if r["kind"] == "internal_only":
            out["blocked"].append(item)
        elif r["kind"] in SIGNOFF:
            if str(signoffs.get(r["id"], "")).strip():
                out["signed"].append(item | {"signoff": str(signoffs[r["id"]]).strip()})
            else:
                out["needs_signoff"].append(item)
        elif r["kind"] == "rumor":
            out["rumor"][(t, tid)] = r["label"] or "rumor (unconfirmed)"
        elif r["kind"] == "reference_only":
            out["reference_only"].append(tid)
    rx = _term_re(out["terms"])
    if rx and file_texts:
        out["held_files"] = sorted(ev for ev, txt in file_texts.items() if rx.search(txt or ""))
    return out

def record_signoffs(con, signed, where, actor=""):
    """Log each sign-off that let a record leave the case, with where it went."""
    for s in signed:
        _log(con, s["rule_id"], "signed_off", f"{where}: {s['signoff']}", actor)

def refusal(result):
    """A plain message for a selection the rules stop, or '' when it may go."""
    lines = []
    if result["blocked"]:
        lines.append("Internal only, take these out: " + "; ".join(f"{b['target_type']} {b['target_id']}" + (f" ({b['label']})" if b["label"] else "") for b in result["blocked"]))
    if result["needs_signoff"]:
        lines.append("Needs a sign-off first: " + "; ".join(f"{b['target_type']} {b['target_id']}" + (f" ({b['label']})" if b["label"] else "") + f": {b['why']}" for b in result["needs_signoff"]))
    return " ".join(lines)
