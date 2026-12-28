#!/usr/bin/env python3
"""The hourly AI sweep over the Actions queue. Standard library only.

usage: ai_sweep.py classify <case>              classify actions and queue the ones an AI may work first
       ai_sweep.py claim <case> [--limit N]     print up to N queued tasks (with context) as JSON and mark them working
       ai_sweep.py claim <case> --ids REF[,REF]  take exactly these tasks (refs like DOC-EV-0514, or ids), queued or not
       ai_sweep.py submit <case> <id> [--failed] [--proposals FILE.json] < result.md     store a write-up for a person to review;
                                                  FILE.json is a list of proposals (facts, links, findings, as below), checked like the sweep's own
       ai_sweep.py run <case> [--limit N]       classify, claim, ask the AI command to work them, submit what it returns
       ai_sweep.py queue <case> --unreviewed | --ids EV-nnnn[,EV-nnnn] [--note TEXT]
                                                queue a full review (DOC- task) of evidence items: every item the AI pass has never reviewed, or these
The AI command is $PRT_AI_COMMAND (default: `claude -p` allowed to read the case's files and to run tools/case_query.py, the read-only case search; see default_command). It receives the prompt on stdin and must print one JSON object
{"results": [{"id": "<task id>", "result_md": "<markdown write-up>"}]} and nothing else. It is NOT given any way to write: the sweep itself stores each
result as a suggestion with review_state `needed`. Nothing here changes an action's status or sends anything. A result may carry "proposals" (facts and links, each backed by an exact quote from an evidence item); datastore/enrich.py checks them and records only the high-confidence ones that verify.
Run it from cron/systemd every 30 minutes; a lock file stops two sweeps from overlapping."""
import datetime, fcntl, json, os, shlex, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import aiqueue, enrich, store   # noqa: E402

PROMPT = """You are the AI pass on one investigation case, working alongside the investigator. Below are tasks from its Triage list that need analysis, not outreach. For each task, use the
facts and history given here, the case data you can search (see CASE DATA below) and the files in the case folder: {case}. Write what you found as short markdown in an impersonal, neutral voice (no "I" or "we"). Use headings such as
"What was checked", "What the evidence shows" and "What is unknown": what was checked, what the evidence shows (cite EV-NNNN ids as given; a task with "evidence" carries that document's text, and its "text_note" says whether that is the whole text), and what is still unknown.
A name in a document is not identity. Before treating a named person as the case's record of that name, compare what the document prints with the name (an address or city, a middle name,
an employer, an age) with the record's facts in the task; when they differ (a different city, a different middle name), say it is probably a different person and propose nothing on the record.
Say plainly when the given material is not enough. Do not invent sources.
WORDING. The person who runs this case is "the investigator": never call them "the founder", "the user", "the owner" or by name. Older notes and evidence summaries in the case say "founder" for the same person:
read it that way and write "investigator". Keep "founder" only for someone who founded an organization, and inside exact quotes.
Add a "Suggested next step" section ONLY when something still has to be done (a question to put to someone, a record to request, a decision for the investigator). When nothing is needed, leave the heading out.
A task may carry "investigator_comments": the investigator's own notes, direction or corrections on that task. Read them first and follow them; where a comment disagrees with the records, say so plainly.
When "previous_ai_result" is given, the investigator has replied to that write-up: answer the comments and revise it. This is a conversation: answer questions directly, and say what you changed.

A task may carry "recorded_from_this_document": facts the automatic ingest step already attached to records (for example "mention" = the document names that exact full name). Check each against the text:
say plainly if a match looks like a different person or organization (a common name, a different middle name or address), and do not propose it again.
A task may carry "county_parcel_records": for each street address written in the evidence, what the county auditor's tax roll says (parcel, owner in LAST FIRST order, mailing address, last sale, value).
Use it to check owners and addresses the evidence mentions: say plainly whether the roll's owner matches the person named, and cite it as "county tax roll (<date>)". An address match alone does not
prove who lives there; an owner who differs is worth stating, not assuming. Do not search for the roll yourself: what is given is all there is.
A task whose ref starts "CAP-" is a page that needs a login (social media and similar). The toolkit's own browser service (Collect > Browser capture) does the capture and files it as evidence before the task reaches you: you never drive a browser, look for a browser tool, or need the social-capture skill, and you must not fail the task for lacking them.
A task whose ref starts "NAR-" asks for a narrative of one record's ties to the case, written only from its "narrative_context" (the investigator's own description, facts, connections with their status, findings, claims and the titles of the evidence that cites it). Its result_md is the narrative alone: plain prose, no headings, no next steps, no proposals. It goes into the record's description, marked as AI-written.
A "DOC-" review that carries "social_capture" is a page the browser service captured (the CAP task that asked for it is closed; this review is the only one): read it the same way.
Its "evidence" is the captured page text. Read it for followers, following, friends, people tagged in posts, and family relationships stated in posts, and propose links (quote the evidence) for what it states. State plainly what the text does and does not contain.
If the text holds only the page header (counts, bio) and no lists or posts, say so, propose nothing, and give as the next step: "sign in again under Collect > Browser capture (test the saved login), then capture the page again": a finished result, not a failure. When no evidence is attached at all, the capture has not run yet: say that and ask for the same step.
ENRICHMENTS. Besides the write-up you may propose changes to the case's records, as a "proposals" list for that task. Three kinds only:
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
  python3 {tool} "{case}" entity "<name or id>"        everything the case holds on one record: aliases, tags, facts, connections, findings, claims, rules
  python3 {tool} "{case}" path "<name>" "<name>"       recorded chains of connections between two records
  python3 {tool} "{case}" evidence EV-nnnn [--offset N] an evidence item's full text, a page at a time (when the text given here was cut)
  python3 {tool} "{case}" find "<query>"               records by query, for example "tag:dps-board" or "type:Business name:*Taft*"
For a document review: look up every person and organization it names (by surname too: "Dr. Lawrence", a maiden name, a business's other name), and say
which the case already holds and how they connect to the case's people. A connection is worth reporting only with a document behind it; cite it.
The tool is read-only. Use nothing else to change the case: your proposals below are the only way anything is recorded.
RULES. "case_rules" in each task are the investigator's standing rules: respect them in the write-up and in proposals. Propose nothing about a person listed
as deceased. Label anything about a rumored connection as a rumor. Never repeat a withheld word ([withheld] in the text). Internal-only evidence may be
used and cited inside the case.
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

def build_prompt(case, tasks, fields):
    """The whole prompt. The synopsis is the same for every task, so it is given once."""
    text = next((t["case_synopsis"] for t in tasks if t.get("case_synopsis")), "")
    tasks = [{k: v for k, v in t.items() if k != "case_synopsis"} for t in tasks]
    return PROMPT.format(case=case, tool=TOOL, fields=", ".join(fields), synopsis=SYNOPSIS.format(text=text) if text else "", tasks=json.dumps(tasks, indent=1, ensure_ascii=False))

def parse_results(text, wanted):
    """Pull the JSON object out of the AI's reply (it may wrap it in a code fence). Returns {id: result_md} for ids that were asked for."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return {str(r["id"]): str(r["result_md"]) for r in data.get("results", []) if isinstance(r, dict) and str(r.get("id")) in wanted and str(r.get("result_md", "")).strip()}

def parse_proposals(text, wanted):
    """{id: [proposal dicts]} from the same reply (anything malformed is simply left out)."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return {}
    return {str(r["id"]): [x for x in r["proposals"] if isinstance(x, dict)] for r in data.get("results", []) if isinstance(r, dict) and str(r.get("id")) in wanted and isinstance(r.get("proposals"), list)}

TOOL = ROOT / "tools" / "case_query.py"

def default_command():
    """`claude -p` allowed to read the case's files and to run the read-only case query tool, and nothing else (no edits, no other commands, no secrets)."""
    return ("claude -p --allowedTools Read,Grep,Glob " + shlex.quote(f"Bash(python3 {TOOL}:*)")
            + " --disallowedTools " + shlex.quote("Read(./secrets/**)") + " " + shlex.quote("Read(./private/**)"))

def run(case, limit=5, command=None, timeout=1800):
    db = Path(case) / "datastore" / "case.db"
    con = store.connect(db)
    made = aiqueue.generate(con); aiqueue.classify_all(con); con.commit()
    tasks = aiqueue.claim(con, limit); con.commit()
    summary = {"generated": made, "claimed": len(tasks), "submitted": 0, "failed": 0}
    if not tasks:
        con.close(); return summary
    from datastore import enrich
    cfg = enrich.settings(case)
    cmd = command or os.environ.get("PRT_AI_COMMAND") or default_command()
    try:
        p = subprocess.run(shlex.split(cmd), input=build_prompt(case, tasks, cfg["fields"]), capture_output=True, text=True, timeout=timeout, cwd=case)
        got = parse_results(p.stdout, {t["id"] for t in tasks}) if p.returncode == 0 else {}
        props = parse_proposals(p.stdout, set(got)) if got else {}
        err = p.stderr.strip()[:300] or f"exit {p.returncode}"
        if len(got) < len(tasks):                                         # keep what the AI said, so a failure can be understood
            keep = Path(case) / "runs" / "ai-sweep-failed"
            keep.mkdir(parents=True, exist_ok=True)
            f = keep / (datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".txt")
            f.write_text(f"exit {p.returncode}\n--- stderr ---\n{p.stderr}\n--- stdout ---\n{p.stdout}")
            err += f"; output kept in runs/ai-sweep-failed/{f.name}"
    except (subprocess.TimeoutExpired, OSError) as e:
        got, props, err = {}, {}, str(e)[:300]
    for t in tasks:
        if t["id"] in got:
            summary["submitted"] += aiqueue.submit(con, t["id"], got[t["id"]], proposals=props.get(t["id"]), cfg=cfg)
        else:
            aiqueue.submit(con, t["id"], f"The AI pass produced no usable result for this task ({err or 'no result returned'}). It will not be retried automatically; set it back to AI on the Actions page to try again.", failed=True)
            summary["failed"] += 1
    con.commit(); con.close()
    return summary

def main(argv):
    if len(argv) < 2 or argv[0] not in ("classify", "claim", "submit", "run", "queue"):
        raise SystemExit(__doc__)
    cmd, case = argv[0], Path(argv[1])
    lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 5
    if cmd == "run":
        lock = open(case / "runs" / ".ai-sweep.lock", "a") if (case / "runs").is_dir() else open("/tmp/prt-ai-sweep.lock", "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(json.dumps({"skipped": "another sweep is running"})); return
        print(json.dumps(run(case, lim))); return
    con = store.connect(case / "datastore" / "case.db")
    if cmd == "classify":
        out = aiqueue.classify_all(con)
    elif cmd == "queue":
        ids = [x.strip().upper() for x in argv[argv.index("--ids") + 1].split(",") if x.strip()] if "--ids" in argv else None
        if ids is None and "--unreviewed" not in argv:
            raise SystemExit("queue: give --unreviewed or --ids")
        note = argv[argv.index("--note") + 1] if "--note" in argv else ""
        out = aiqueue.queue_reviews(con, ids, note=note, actor="ai-sweep")
    elif cmd == "claim":
        ids = [x.strip() for x in argv[argv.index("--ids") + 1].split(",") if x.strip()] if "--ids" in argv else None
        out = aiqueue.claim(con, lim, refs=ids)
    else:
        props = None
        if "--proposals" in argv:
            props = json.loads(Path(argv[argv.index("--proposals") + 1]).read_text())
            props = props.get("proposals", props) if isinstance(props, dict) else props
            if not isinstance(props, list):
                raise SystemExit("--proposals: the file must hold a list of proposals")
        tid = argv[2]
        row = con.execute("SELECT id FROM actions WHERE ref=? OR id=?", (tid, tid)).fetchone()
        out = {"stored": aiqueue.submit(con, row[0] if row else tid, sys.stdin.read(), failed="--failed" in argv, proposals=props, cfg=enrich.settings(case))}
        if props is not None and out["stored"]:
            out["proposals"] = dict(con.execute("SELECT status, COUNT(*) FROM ai_enrichments WHERE action_id=? GROUP BY status", (row[0] if row else tid,)).fetchall())
    con.commit(); con.close()
    print(json.dumps(out, indent=1))

if __name__ == "__main__":
    main(sys.argv[1:])
