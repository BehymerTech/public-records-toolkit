"""The life of a records request or outreach: events, deadlines, who has to move next. Standard library only.

Derived from the request and reply patterns in a real case (Ohio R.C. 149.43 requests, Michigan FOIA requests, state-agency
and portal replies): an acknowledgment or auto-reply, an extension notice, a fee estimate that needs a decision, a status
update with a delay, a partial or full release to review, a denial that cites an exemption, a clarification request, and our
own follow-ups and complaints.
"""
import datetime

EVENT_KINDS = {
    "submitted": "Submitted", "acknowledged": "Acknowledged", "extension": "Extension notice", "fee_estimate": "Fee estimate",
    "status_update": "Status update", "clarification": "Clarification requested", "partial_release": "Partial release",
    "released": "Released in full", "denied": "Denied or withheld", "followup_sent": "Follow-up sent",
    "appeal": "Appeal or complaint", "note": "Note", "closed": "Closed",
}
# who has to move next after each kind of event
YOUR_MOVE = {"fee_estimate": "fee decision", "clarification": "reply needed", "partial_release": "review release",
             "released": "review release", "denied": "decide on appeal"}
STALE_DAYS = 14

# deadlines set by law. Ohio R.C. 149.43 has no fixed day count ("promptly", "reasonable period"), so nothing is invented for it.
RULES = {
    "MI": {"label": "Michigan FOIA", "respond_business_days": 5, "extension_business_days": 10},
}
DUE_BASES = ("statutory", "agency-stated", "requested", "own")

def parse(d):
    try:
        return datetime.date.fromisoformat((d or "")[:10])
    except ValueError:
        return None

def add_business_days(start, n):
    """n business days after start (weekends skipped; holidays are not known, so a due date can be a day early)."""
    d = start if isinstance(start, datetime.date) else parse(start)
    if d is None:
        return None
    while n > 0:
        d += datetime.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d.isoformat()

def suggest_due(jurisdiction, sent_date, extended=False):
    """The statutory due date when the law gives one, else None."""
    rule = RULES.get(jurisdiction)
    if not rule or not parse(sent_date):
        return None
    days = rule["respond_business_days"] + (rule["extension_business_days"] if extended else 0)
    return add_business_days(sent_date, days)

def assess(action, last_event_kind, last_activity, today=None):
    """Return (phase, reasons) for an action row (dict-like) given its latest non-note event kind and last activity date."""
    today = today or datetime.date.today()
    st = action["status"]
    if st == "complete":
        return "closed", []
    if st == "on_hold":
        return "on hold", []
    if st == "with_agency":
        return "with agency", []                   # handed to an agency on purpose: waiting on them, nothing is flagged until it comes back                       # paused on purpose: nothing is flagged as overdue or stale until it is taken off hold
    reasons = []
    kind = action["kind"]
    if kind == "draft" or (st == "new" and kind in ("records_request", "outreach")):
        phase = "not sent"
    elif kind == "follow_up":
        phase = "to do"
    elif last_event_kind in YOUR_MOVE:
        phase = "your move"
        reasons.append(YOUR_MOVE[last_event_kind])
    else:
        phase = "waiting on agency"
    due = parse(action["due_date"])
    if due and due < today:
        reasons.append(f"overdue by {(today - due).days} days")
    if phase == "waiting on agency" and kind in ("records_request", "outreach"):
        la = parse(last_activity) or parse(action["sent_date"])
        if la and (today - la).days >= STALE_DAYS and not (due and due >= today):
            reasons.append(f"no activity for {(today - la).days} days")
    return phase, reasons
