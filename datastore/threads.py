"""Import a records-request email thread into an action's history. Standard library only; reads files, never a mailbox account.

Export the messages from your mail program as .eml files (a folder of them) or one .mbox file, then:

    python3 -m datastore.threads CASE_FOLDER PATH [--action REF] [--me you@example.org ...] [--dry-run]

Each message becomes an event on the request it belongs to (action_events: submitted, acknowledged, extension, fee estimate,
partial or full release, denial, clarification, status update, follow-up). Nothing is sent and nothing is guessed silently:
- A message belongs to an action when the action's thread_ref or portal_ref appears in its headers or subject, when it replies to a
  message already placed on that action, or when you name the action with --action. Anything else is reported as unmatched.
- The event kind is a suggestion from the wording (see classify), and the summary says so. Change it on the Actions page.
- Re-importing never duplicates: a message already on the action (same Message-ID) is skipped.
- Addresses in --me mark your own messages (the first on a request = submitted, later ones = follow-up sent). With none given, every
  message is read as incoming, so name your address.
Capture the original messages as evidence yourself (an EV item with the .eml files) so the events can cite them.
"""
import argparse, datetime, email, email.policy, email.utils, mailbox, re, sys
from pathlib import Path
from . import actions, lifecycle, store

SNIPPET = 280
# first match wins, so the most consequential readings come first
RULES = (
    ("denied", r"\b(den(y|ied|ial)|withh[eo]ld|withheld|exempt(ion|ed)?|no responsive records|unable to provide|cannot provide)\b"),
    ("clarification", r"\b(clarif(y|ication)|narrow(ing)? (your|the) request|more information|please specify|which records)\b"),
    ("extension", r"\b(extend(ed|ing)?|extension|additional time|need more time|more time)\b"),
    ("fee_estimate", r"\b(fee estimate|estimated (cost|fee)|deposit|invoice|cost of (copies|producing)|will cost|charges? of \$)"),
    ("partial_release", r"\b(partial(ly)?|first (batch|installment)|rolling (release|production)|some of the (records|documents))\b"),
    ("released", r"\b(attached|enclosed|please find|responsive (records|documents)|released|are available (at|on|for)|download)\b"),
    ("acknowledged", r"\b(received your|we have received|acknowledg|thank you for (your|submitting)|request (has been )?(received|logged|assigned)|auto-?reply)\b"),
)

def classify(text, mine, first_mine=False):
    """Suggest an event kind for one message from its subject and body."""
    if mine:
        return "submitted" if first_mine else "followup_sent"
    t = (text or "")[:4000].lower()
    for kind, rx in RULES:
        if re.search(rx, t):
            return kind
    return "status_update"

def _text(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    try:
        body = part.get_content() if part else ""
    except (LookupError, UnicodeDecodeError):
        body = ""
    if part is not None and part.get_content_type() == "text/html":
        body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"\s+", " ", body).strip()

def _ids(value):
    return re.findall(r"<[^<>\s]+>", value or "")

def read(path):
    """Yield one dict per message from a .eml file, a folder of .eml files, or an .mbox file."""
    p = Path(path)
    files = sorted(p.rglob("*.eml")) if p.is_dir() else [p]
    for f in files:
        if f.suffix.lower() == ".mbox" or (f.suffix.lower() != ".eml" and f.is_file() and f.read_bytes()[:5] == b"From "):
            box = mailbox.mbox(str(f))
            try:
                msgs = [(f"{f.name}#{i}", email.message_from_bytes(m.as_bytes(), policy=email.policy.default)) for i, m in enumerate(box)]
            finally:
                box.close()
        else:
            msgs = [(f.name, email.message_from_bytes(f.read_bytes(), policy=email.policy.default))]
        for name, m in msgs:
            try:
                d = email.utils.parsedate_to_datetime(str(m.get("Date", "")))
                date = d.astimezone(datetime.timezone.utc).date().isoformat() if d.tzinfo else d.date().isoformat()
            except (TypeError, ValueError):
                date = ""
            yield {"file": name, "message_id": (_ids(str(m.get("Message-ID", ""))) or [""])[0], "refs": _ids(str(m.get("In-Reply-To", ""))) + _ids(str(m.get("References", ""))),
                   "subject": re.sub(r"\s+", " ", str(m.get("Subject", ""))).strip(), "from": str(m.get("From", "")), "to": str(m.get("To", "")),
                   "date": date, "body": _text(m), "headers": " ".join(f"{k}: {v}" for k, v in m.items() if k.lower().startswith(("x-gm-thrid", "thread-", "x-request")))}

def _addr(s):
    return {a.lower() for _, a in email.utils.getaddresses([s]) if a}

def import_path(con, path, action_ref=None, me=(), dry_run=False):
    """Place each message on its action. Returns {"events": [...], "skipped": n, "unmatched": [...]}; commits unless dry_run."""
    msgs = sorted(read(path), key=lambda m: (m["date"] or "9999", m["file"]))
    mine = {a.lower() for a in me}
    cur = con.execute("SELECT id, ref, thread_ref, portal_ref, title FROM actions")
    acts = [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
    forced = None
    if action_ref:
        forced = next((a for a in acts if a["ref"] == action_ref), None)
        if forced is None:
            raise ValueError(f"no action with ref {action_ref!r}")
    placed = {}                                                    # message id -> action id (for replies)
    for r in con.execute("SELECT message_ref, action_id FROM action_events WHERE message_ref != ''"):
        placed[r[0]] = r[1]
    seen_mine = {r[0] for r in con.execute("SELECT DISTINCT action_id FROM action_events WHERE kind IN ('submitted','followup_sent')")}
    out = {"events": [], "skipped": 0, "unmatched": []}
    for m in msgs:
        hay = (m["subject"] + " " + m["headers"] + " " + " ".join(m["refs"])).lower()
        act = forced
        if act is None:
            for a in acts:
                if a["thread_ref"] and a["thread_ref"].lower() in hay or a["portal_ref"] and a["portal_ref"].lower() in (hay + " " + m["body"][:600].lower()):
                    act = a; break
        if act is None:
            for ref in m["refs"]:
                if ref in placed:
                    act = next((a for a in acts if a["id"] == placed[ref]), None); break
        if act is None:
            out["unmatched"].append({"file": m["file"], "subject": m["subject"], "from": m["from"], "date": m["date"]})
            continue
        ref_id = m["message_id"] or f"file:{m['file']}"
        if con.execute("SELECT 1 FROM action_events WHERE action_id=? AND message_ref=?", (act["id"], ref_id)).fetchone():
            out["skipped"] += 1; placed[m["message_id"]] = act["id"]; continue
        is_mine = bool(mine & _addr(m["from"]))
        kind = classify(m["subject"] + " " + m["body"], is_mine, act["id"] not in seen_mine)
        if is_mine:
            seen_mine.add(act["id"])
        snippet = m["body"][:SNIPPET] + ("…" if len(m["body"]) > SNIPPET else "")
        summary = f"(suggested from the wording) {m['from']} to {m['to']}: {m['subject']}. {snippet}".strip()
        ev = {"action": act["ref"], "date": m["date"] or store.today(), "kind": kind, "subject": m["subject"], "from": m["from"], "message_ref": ref_id}
        out["events"].append(ev)
        if m["message_id"]:
            placed[m["message_id"]] = act["id"]
        if not dry_run:
            actions.add_event(con, act["id"], ev["date"], kind, summary, "", ref_id)
    if not dry_run:
        con.commit()
    return out

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("case"); ap.add_argument("path")
    ap.add_argument("--action", help="the action ref every message belongs to (default: match by thread or portal reference)")
    ap.add_argument("--me", action="append", default=[], help="your own address (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    db = Path(a.case) / "datastore" / "case.db"
    con = store.connect(db)
    try:
        r = import_path(con, a.path, a.action, a.me, a.dry_run)
    except ValueError as e:
        sys.exit(str(e))
    finally:
        con.close()
    for e in r["events"]:
        print(f"{'would add' if a.dry_run else 'added'} {e['date']} {e['kind']:<16} {e['action']}: {e['subject']}")
    for u in r["unmatched"]:
        print(f"unmatched {u['date']} {u['from']}: {u['subject']}")
    print(f"{len(r['events'])} events, {r['skipped']} already there, {len(r['unmatched'])} unmatched")

if __name__ == "__main__":
    main()
