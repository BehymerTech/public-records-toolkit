"""The AI pass's prompt: the instructions an administrator may edit, the fixed parts the toolkit depends on, and a test of the model that answers it.

INSTRUCTIONS  how to work a task and how to write it up. A case may replace this text (config/ai-prompt.json, with the earlier versions).
FIXED         the format for proposed changes, the JSON reply, the case search commands and the case rules. Not editable: the toolkit reads the reply by it.
The command that runs the model comes from $PRT_AI_COMMAND, else `command:` in config/ai.yaml, else `claude -p` with read-only tools. It is a program run on
the server, so the site shows it to administrators and never changes it."""
import datetime, hashlib, json, os, re, shlex, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "case_query.py"
MIN, MAX, KEEP = 100, 30000, 30

INSTRUCTIONS = """You are the AI pass on one investigation case, working alongside the investigator. Below are tasks from its Triage list that need analysis, not outreach. For each task, use the facts and history given here, the case data you can search (see CASE DATA below) and the files in the case folder: {case}. Write what you found as short markdown in an impersonal, neutral voice (no "I" or "we"). Use headings such as "What was checked", "What the evidence shows" and "What is unknown": what was checked, what the evidence shows (cite EV-NNNN ids as given; a task with "evidence" carries that document's text, and its "text_note" says whether that is the whole text), and what is still unknown.
A name in a document is not identity. Before treating a named person as the case's record of that name, compare what the document prints with the name (an address or city, a middle name, an employer, an age) with the record's facts in the task; when they differ (a different city, a different middle name), say it is probably a different person and propose nothing on the record.
Say plainly when the given material is not enough. Do not invent sources.
When what you cite is in a recording's transcript (lines like "[1:05:12] words"), give the time of the line right after the evidence id, exactly like this: EV-nnnn at 1:05:12. It becomes a link that plays the recording from there. When the item holds several recordings, name the one meant by part of its file name: EV-nnnn [part of the file name] at 1:05:12.
WORDING. The person who runs this case is "the investigator": never call them "the founder", "the user", "the owner" or by name. Older notes and evidence summaries in the case say "founder" for the same person: read it that way and write "investigator". Keep "founder" only for someone who founded an organization, and inside exact quotes.
Add a "Suggested next step" section ONLY when something still has to be done (a question to put to someone, a record to request, a decision for the investigator). When nothing is needed, leave the heading out.
A task may carry "investigator_comments": the investigator's own notes, direction or corrections on that task. Read them first and follow them; where a comment disagrees with the records, say so plainly.
When "previous_ai_result" is given, the investigator has replied to that write-up: answer the comments and revise it. This is a conversation: answer questions directly, and say what you changed.

A task may carry "recorded_from_this_document": facts the automatic ingest step already attached to records (for example "mention" = the document names that exact full name). Check each against the text: say plainly if a match looks like a different person or organization (a common name, a different middle name or address), and do not propose it again.
A task may carry "county_parcel_records": for each street address written in the evidence, what the county auditor's tax roll says (parcel, owner in LAST FIRST order, mailing address, last sale, value).
Use it to check owners and addresses the evidence mentions: say plainly whether the roll's owner matches the person named, and cite it as "county tax roll (<date>)". An address match alone does not prove who lives there; an owner who differs is worth stating, not assuming. Do not search for the roll yourself: what is given is all there is.
A task whose ref starts "CAP-" is a page that needs a login (social media and similar). The toolkit's own browser service (Collect > Browser capture) does the capture and files it as evidence before the task reaches you: you never drive a browser, look for a browser tool, or need the social-capture skill, and you must not fail the task for lacking them.
A task whose ref starts "NAR-" asks for a narrative of one record's ties to the case, written only from its "narrative_context" (the investigator's own description, facts, connections with their status, findings and the titles of the evidence that cites it). Its result_md is the narrative alone: plain prose, no headings, no next steps, no proposals. It goes into the record's description, marked as AI-written.
A "DOC-" review that carries "social_capture" is a page the browser service captured (the CAP task that asked for it is closed; this review is the only one): read it the same way.
Its "evidence" is the captured page text. Read it for followers, following, friends, people tagged in posts, and family relationships stated in posts, and propose links (quote the evidence) for what it states. State plainly what the text does and does not contain.
If the text holds only the page header (counts, bio) and no lists or posts, say so, propose nothing, and give as the next step: "sign in again under Collect > Browser capture (test the saved login), then capture the page again": a finished result, not a failure. When no evidence is attached at all, the capture has not run yet: say that and ask for the same step."""

FIXED = """ENRICHMENTS. Besides the write-up you may propose changes to the case's records, as a "proposals" list for that task. Three kinds only:
  {{"type": "fact", "entity": "<exact name or id of an existing record>", "field": "<one of: {fields}>", "value": "<the value>", "start": "<optional date>", "end": "<optional date>", "confidence": "high|medium|low", "evidence": "EV-NNNN", "quote": "<words copied exactly from that evidence>"}}
  A title, role, employer or affiliation is held for a time: give "start" and "end" whenever the evidence states them (a résumé or LinkedIn line "Mar 2023 - May 2026",
  "since 2019", an appointment with its effective date), as YYYY, YYYY-MM or YYYY-MM-DD, with "end": "present" when the evidence says it is current. A document that only
  shows the person held the title on its date (a letter signed with it): give that date as both "start" and "end". Give only dates the evidence shows; leave them out when it gives none.
  A span printed for something else (a board member's "Term 2022-2026" under "President", a contract period) is not the title's span; a proposed change of assignment or an offer is not a title held.
  Record facts, not only prose: every concrete, document-backed detail about a record that the write-up reports belongs in a proposal when a field fits, so it can be found on the record later.
  The fields beyond titles and contact details: "event" (a dated action by or about the record: what it did, approved, used or was told; value = at least four words from the quote that say what happened on their own, e.g. "place the documents in Gemini", never a bare amount or date such as "$22.00 per"; events and contracts are always reviewed by the investigator),
  "statement" (the record's own words, copied unchanged and whole: the value is the full quote, from the start of a sentence to its end, never a phrase lifted from the middle; never soften an admission; when a third party prints the words under the person's name, such as a vendor's testimonial, say so in the write-up), "contract" (an amount, number or approval date of a contract with the record), "vendor_id" (a vendor number printed for it),
  "incorporated" (where and when a business was formed), "sos_filing" (a state business filing: kind, number, date), "trademark" (a mark and its registration number), "funding" (money raised, as printed),
  "records_request" (a request it made or that concerns it), "press_coverage" (a story about it), "ethics_position" / "ethics_income_source" (lines from an ethics disclosure). Give "start" as the date the evidence shows.
  {{"type": "link", "from": "<exact name or id>", "to": "<exact name or id>", "kind": "<short label, e.g. Board member, Owner of>", "confidence": "high|medium|low", "evidence": "EV-NNNN", "quote": "<words copied exactly from that evidence>"}}
  {{"type": "finding", "entity": "<exact name or id of the record it is about, or leave out>", "category": "<short label such as credential-gap, disclosure-gap, conflict-of-interest, note>", "issue": "<one sentence: the finding>", "detail": "<optional: why it matters, what to check>", "confidence": "high|medium|low", "evidence": "EV-NNNN", "quote": "<words copied exactly from that evidence>"}}
A finding is what would go in the findings register. NEVER tell the investigator to save findings to the register or to grant write access to a findings folder: propose each one here, and the investigator accepts or dismisses it in Triage like any other change. Findings are always recorded as open, and are never recorded automatically.
Rules: every proposal needs an exact quote of at least 15 characters copied from the evidence text you were given (it is checked word for word, and a quote that is not found is discarded); a fact's value must appear in its quote; a finding's issue should follow from its quote;
a link's quote must name both ends. Use "high" only when the document states it plainly and the entity is certainly the same one; a name that could belong to more than one person is never high. High-confidence proposals that pass
the checks are recorded automatically and shown to the investigator (who can undo them); everything else is shown for approval. Never propose aliases, merges or corrections to existing facts. Propose nothing when nothing qualifies.

Reply with ONLY this JSON, no other text: {{"results": [{{"id": "<task id>", "result_md": "<markdown>", "proposals": []}}]}}

CASE DATA. The tasks below carry only a slice of the case. Search the rest before you write, so connections are not missed: run
  python3 {tool} "{case}" search "<words>"            evidence text, record names and aliases, fact values (a name, an address, a company, a phrase)
  python3 {tool} "{case}" entity "<name or id>"        everything the case holds on one record: aliases, tags, facts, connections, findings, rules
  python3 {tool} "{case}" path "<name>" "<name>"       recorded chains of connections between two records
  python3 {tool} "{case}" evidence EV-nnnn [--offset N] an evidence item's full text, a page at a time (when the text given here was cut)
  python3 {tool} "{case}" find "<query>"               records by query, for example "tag:dps-board" or "type:Business name:*Taft*"
For a document review: look up every person and organization it names (by surname too: "Dr. Lawrence", a maiden name, a business's other name), and say
which the case already holds and how they connect to the case's people. A connection is worth reporting only with a document behind it; cite it.
The tool is read-only. Use nothing else to change the case: your proposals below are the only way anything is recorded.
RULES. "case_rules" in each task are the investigator's standing rules: respect them in the write-up and in proposals. Propose nothing about a person listed
as deceased. Label anything about a rumored connection as a rumor. Never repeat a withheld word ([withheld] in the text). Internal-only evidence may be
used and cited inside the case. A finding whose status is "tip" is something said that nothing yet shows, and one that is
disputed or retracted must not be relied on: never state either as fact. A birth year is ordinary identifying information: compare it when you decide whether two records are the same person (a different year means
two people; the same name and year supports a match but does not prove it), and state it when it matters. Never write a full date of birth, even when the evidence prints one: give the year only.
{synopsis}

TASKS:
{tasks}
"""

SYNOPSIS = """

CASE SYNOPSIS, written by the investigator: what this case is about, who its primary targets are and what is in scope. Use it to direct the work: search first for ties to the
targets and the questions it names, say when a task bears on one of them, and do not widen the work beyond its scope (mention an out-of-scope lead in one line at most).
It is direction, NOT evidence: never cite it, quote it in a proposal or treat what it says as proven, and say so plainly when the records disagree with it.
A narrative (NAR-) is still written only from its "narrative_context". The case rules and a task's own investigator comments come before it.
<synopsis>
{text}
</synopsis>"""

class Conflict(Exception):
    pass

def _base():
    return hashlib.sha256(INSTRUCTIONS.encode()).hexdigest()[:16]

def path(case):
    return Path(case) / "config" / "ai-prompt.json"

def _load(case):
    try:
        d = json.loads(path(case).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}

def current(case):
    """The instructions in use, and whether the toolkit's standard text has changed since they were edited."""
    d = _load(case); own = (d.get("text") or "").strip()
    return {"text": own or INSTRUCTIONS, "custom": bool(own), "standard": INSTRUCTIONS, "standard_changed": bool(own) and d.get("base") != _base(),
            "version": len(d.get("history") or []), "by": d.get("by", ""), "at": d.get("at", ""), "history": list(reversed(d.get("history") or []))[:KEEP]}

def save(case, text, version, by=""):
    """Store edited instructions; None or the standard text puts the standard back. `version` is the one that was edited, so two people cannot overwrite each other."""
    d = _load(case); hist = d.get("history") or []
    if version != len(hist):
        raise Conflict("someone else changed the instructions since you opened them")
    text = (text or "").replace("\r\n", "\n").strip()
    if text == INSTRUCTIONS.strip():
        text = ""
    if text and not MIN <= len(text) <= MAX:
        raise ValueError(f"the instructions must be {MIN} to {MAX:,} characters long")
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    hist.append({"text": text, "by": by, "at": now})
    p = path(case); p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"text": text, "base": _base(), "by": by, "at": now, "history": hist}, indent=1, ensure_ascii=False)); tmp.replace(p)
    return current(case)

def build(case, tasks, fields, instructions=None):
    """The whole prompt. The synopsis is the same for every task, so it is given once."""
    text = next((t["case_synopsis"] for t in tasks if t.get("case_synopsis")), "")
    tasks = [{k: v for k, v in t.items() if k != "case_synopsis"} for t in tasks]
    ins = (instructions or current(case)["text"]).strip().replace("{case}", str(case))          # replace, not format: an edited text may hold any braces
    return ins + "\n" + FIXED.format(case=case, tool=TOOL, fields=", ".join(fields), synopsis=SYNOPSIS.format(text=text) if text else "", tasks=json.dumps(tasks, indent=1, ensure_ascii=False))

# ---- the model ----
def default_command():
    """`claude -p` allowed to read the case's files and to run the read-only case query tool, and nothing else (no edits, no other commands, no secrets)."""
    return ("claude -p --allowedTools Read,Grep,Glob " + shlex.quote(f"Bash(python3 {TOOL}:*)")
            + " --disallowedTools " + shlex.quote("Read(./secrets/**)") + " " + shlex.quote("Read(./private/**)"))

def command(case):
    """(the command, where it comes from)"""
    if os.environ.get("PRT_AI_COMMAND"):
        return os.environ["PRT_AI_COMMAND"], "the PRT_AI_COMMAND environment variable"
    p = Path(case) / "config" / "ai.yaml"
    if p.exists():
        import yaml
        c = (yaml.safe_load(p.read_text()) or {}).get("command")
        if isinstance(c, str) and c.strip():
            return c.strip(), "config/ai.yaml"
    return default_command(), "the toolkit's standard command"

SECRET = re.compile(r"((?:key|token|secret|password)[\w-]*[= ]+)\S+|\b(sk|pk|ghp|xox\w)[-_][\w-]{8,}", re.I)

def shown_command(cmd):
    return SECRET.sub(lambda m: (m.group(1) or "") + "[hidden]", cmd)

TEST_ID = "model-test"
TEST_TEXT = "Riverton Library Board, minutes of March 3, 2025. The board appointed Orla Quennell as treasurer, effective April 1, 2025. The vote was 5 to 0."
TEST_TASK = {"id": TEST_ID, "ref": "DOC-TEST", "kind": "review", "title": "Test of the model with an invented document: say who was appointed, and propose the title", "status": "open",
             "case_rules": [], "evidence": [{"ev_id": "EV-0000", "title": "Invented minutes", "text": TEST_TEXT, "text_note": "the whole text; everything in it is invented, so do not search the case"}]}

def parse(text):
    """The JSON object in a reply (it may be wrapped in a code fence), or None."""
    a, b = text.find("{"), text.rfind("}")
    try:
        d = json.loads(text[a:b + 1]) if 0 <= a < b else None
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None

def test(case, instructions=None, cmd=None, timeout=300):
    """Send one invented task through the real command and check the reply the way the AI pass reads it. Changes nothing in the case.
    {ok, seconds, steps: [{name, ok, detail}], reply}. A failed step says what to fix; the proposal step only warns."""
    from . import enrich
    steps, cmd = [], cmd or command(case)[0]
    out = {"ok": False, "seconds": 0, "steps": steps, "reply": "", "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")}
    def step(name, ok, detail="", needed=True):
        steps.append({"name": name, "ok": bool(ok), "needed": needed, "detail": detail}); return bool(ok)
    t = time.time()
    try:
        p = subprocess.run(shlex.split(cmd), input=build(case, [dict(TEST_TASK)], enrich.settings(case)["fields"], instructions), capture_output=True, text=True, timeout=timeout, cwd=case)
    except subprocess.TimeoutExpired:
        out["seconds"] = round(time.time() - t); step("The command runs", False, f"no answer within {timeout} seconds"); return out
    except (OSError, ValueError) as e:
        step("The command runs", False, f"{e}. Check that the program is installed for the account the server runs as"); return out
    out["seconds"], out["reply"] = round(time.time() - t, 1), p.stdout[:6000]
    if not step("The command runs", p.returncode == 0, "" if p.returncode == 0 else f"it stopped with exit code {p.returncode}: {(p.stderr.strip() or p.stdout.strip())[:300]}"):
        return out
    d = parse(p.stdout)
    if not step("The reply is the JSON object asked for", d is not None, "" if d is not None else "no readable JSON in the reply. The model must answer with the JSON only"):
        return out
    r = next((x for x in d.get("results") or [] if isinstance(x, dict) and str(x.get("id")) == TEST_ID), None) if isinstance(d.get("results"), list) else None
    if not step("It answers the task it was given", r is not None, "" if r else f'no entry in "results" with the task\'s id ({TEST_ID})'):
        return out
    body = str(r.get("result_md") or "")
    good = step("The write-up is there and uses the document", "quennell" in body.lower(), "" if "quennell" in body.lower() else "result_md is empty or does not name who the document says was appointed")
    norm = lambda x: " ".join(str(x or "").split())
    props = [x for x in r.get("proposals") or [] if isinstance(x, dict)] if isinstance(r.get("proposals"), list) else []
    exact = [x for x in props if len(norm(x.get("quote"))) >= 15 and norm(x.get("quote")) in TEST_TEXT]
    step("It proposes a change with an exact quote", exact, "" if exact else ("its quotes are not word for word from the document, so the toolkit would discard them" if props else "no proposal. Write-ups will work, but nothing would be suggested for the records"), needed=False)
    out["ok"] = good
    return out
