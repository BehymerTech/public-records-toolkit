#!/usr/bin/env python3
"""Legistar Web API connector. stdin: {"client", "mode": events|matters|votes, "since"?, "body"?, "limit"?, "fixture"?}; stdout: connector JSON.
API: https://webapi.legistar.com/v1/<client>/ (bodies, events, events/<id>/eventitems, eventitems/<id>/votes, matters, matters/<id>/histories).
Response shapes verified live 2026-12-10 against client "seattle" (open; a plain UA worked, but the toolkit's URL-bearing UA was answered 403 by the firewall afterwards); "nyc" and "chicago" answered 403 to anonymous calls, so a token or agency
permission is needed there. Standard library only; requests 1 s apart; the optional LEGISTAR_TOKEN env var is sent as ?token=."""
import datetime as dt, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "public-records-toolkit/1.0"          # still names the tool; Legistar's firewall refuses a User-Agent that contains a URL
PAGE, MAX_PAGES, TIMEOUT = 1000, 5, 60
DROP_KEY = re.compile(r"(phone|email|ssn|(?<!year_of_)(?<!year of )birth(?![ _]?year)|dob)", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

def clean(o):
    """Drop contact and identity fields and scrub e-mail addresses out of free text."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items() if not DROP_KEY.search(k)}
    if isinstance(o, list):
        return [clean(v) for v in o]
    return EMAIL.sub("[email removed]", o) if isinstance(o, str) else o

def get(client, path, params=None):
    time.sleep(1.0)
    q = dict(params or {})
    if os.environ.get("LEGISTAR_TOKEN"):
        q["token"] = os.environ["LEGISTAR_TOKEN"]
    url = f"https://webapi.legistar.com/v1/{urllib.parse.quote(client)}/{path}" + ("?" + urllib.parse.urlencode(q, safe="$'(),") if q else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA}), timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SystemExit(f"Legistar answered HTTP {e.code} for client '{client}': this client requires an API token or blocks anonymous calls (set LEGISTAR_TOKEN under Settings, API tokens, or ask the agency). Legistar's firewall has also been seen to answer 403 to a User-Agent that contains a URL")
        if e.code == 404:
            raise SystemExit(f"Legistar answered HTTP 404 for {path}: check the client slug '{client}'")
        raise SystemExit(f"Legistar answered HTTP {e.code} for {path}")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise SystemExit(f"Legistar request failed for {path}: {e}")

def get_all(client, path, params):
    out = []
    for page in range(MAX_PAGES):
        rows = get(client, path, {**params, "$top": PAGE, "$skip": page * PAGE})
        if not isinstance(rows, list):
            raise SystemExit(f"unexpected response shape from Legistar for {path}")
        out += rows
        if len(rows) < PAGE:
            break
    return out

def body_filter(body, field_name, field_id):
    if not body:
        return ""
    return f" and {field_id} eq {int(body)}" if str(body).isdigit() else f" and {field_name} eq '{str(body).replace(chr(39), chr(39) * 2)}'"

def collect(a):
    client, mode = a["client"], a["mode"]
    since = a["since"]
    if mode == "events" or mode == "votes":
        flt = f"EventDate ge datetime'{since}'" + body_filter(a.get("body"), "EventBodyName", "EventBodyId")
        events = get_all(a["client"], "events", {"$filter": flt, "$orderby": "EventDate desc"})
        c = {"client": client, "mode": mode, "since": since, "events": events}
        if mode == "votes":
            today = dt.date.today().isoformat()
            past = [e for e in events if (e.get("EventDate") or "")[:10] <= today][:int(a["limit"])]
            c["eventitems"], c["votes"] = {}, {}
            for e in past:
                items = get(client, f"events/{e['EventId']}/eventitems", {"AgendaNote": 0, "MinutesNote": 0, "Attachments": 0})
                c["eventitems"][str(e["EventId"])] = items
                for it in items:
                    if it.get("EventItemPassedFlag") is not None or it.get("EventItemActionName"):
                        v = get(client, f"eventitems/{it['EventItemId']}/votes")
                        if v:
                            c["votes"][str(it["EventItemId"])] = v
        return c
    flt = f"MatterLastModifiedUtc ge datetime'{since}'" + body_filter(a.get("body"), "MatterBodyName", "MatterBodyId")
    matters = get_all(client, "matters", {"$filter": flt, "$orderby": "MatterLastModifiedUtc desc"})
    hist = {str(m["MatterId"]): get(client, f"matters/{m['MatterId']}/histories") for m in matters[:int(a["limit"])]}
    return {"client": client, "mode": mode, "since": since, "matters": matters, "histories": hist}

YES = {"in favor", "favor", "aye", "yes", "yea", "affirmative"}
NO = {"opposed", "oppose", "nay", "no", "against", "negative"}
ABSTAIN = {"abstain", "abstained", "recused", "recuse", "present", "abstention"}
ABSENT = {"absent", "excused", "not present", "excused absence", "unexcused"}

def ballot(name):
    n = (name or "").strip().lower()
    return "Yes" if n in YES else "No" if n in NO else "Abstain" if n in ABSTAIN else "Absent" if n in ABSENT else None

def day(s):
    return (s or "")[:10]

def cell(v):
    return str(v if v is not None else "").replace("|", "/").replace("\n", " ").replace("\r", "")[:120]

def build(c, a, collected):
    c = clean(c)
    client, mode = c["client"], c["mode"]
    site = f"https://{client}.legistar.com/"
    base = {"title": f"Legistar {client}: {mode} since {c['since']}", "type": "document", "tier": "T1", "source_location": f"https://webapi.legistar.com/v1/{client}/", "collected": collected}
    notes, rows, originals = [], [], []
    if mode == "events":
        for e in c["events"]:
            rows.append(f"| {day(e.get('EventDate'))} {cell(e.get('EventTime'))} | {cell(e.get('EventBodyName'))} | {cell(e.get('EventAgendaStatusName'))} | {cell(e.get('EventMinutesStatusName'))} | {cell(e.get('EventLocation'))} |")
            files = [f"- [{k}]({e[k]})" for k in ("EventAgendaFile", "EventMinutesFile") if e.get(k)]
            notes.append({"kind": "event", "meeting_date": day(e.get("EventDate")), "meeting_type": e.get("EventBodyName", ""), "title": f"{e.get('EventBodyName', '')} meeting",
                          "record_ref": f"legistar:{client}:event:{e['EventId']}", "source_url": e.get("EventInSiteURL") or site,
                          "body_md": f"- Agenda status: {e.get('EventAgendaStatusName')}\n- Minutes status: {e.get('EventMinutesStatusName')}\n" + "\n".join(files)})
        head = "| Date | Body | Agenda | Minutes | Location |\n|---|---|---|---|---|\n"
        originals.append({"filename": "events.json", "text": json.dumps(c["events"], indent=1, sort_keys=True)})
        n = len(c["events"])
    elif mode == "matters":
        for m in c["matters"]:
            h = c["histories"].get(str(m["MatterId"]))
            rows.append(f"| {cell(m.get('MatterFile'))} | {cell(m.get('MatterTypeName'))} | {cell(m.get('MatterStatusName'))} | {day(m.get('MatterIntroDate'))} | {cell(m.get('MatterTitle'))} | {len(h) if h is not None else 'not read'} |")
        head = "| File | Type | Status | Introduced | Title | History rows |\n|---|---|---|---|---|---|\n"
        originals.append({"filename": "matters.json", "text": json.dumps({"matters": c["matters"], "histories": c["histories"]}, indent=1, sort_keys=True)})
        n = len(c["matters"])
    elif mode == "votes":
        by_id = {str(e["EventId"]): e for e in c["events"]}
        for eid, items in c["eventitems"].items():
            e = by_id.get(eid, {})
            for it in items:
                v = c["votes"].get(str(it["EventItemId"]))
                if not v:
                    continue
                ballots, other = {}, []
                for x in sorted(v, key=lambda x: x.get("VoteSort") or 0):
                    b = ballot(x.get("VoteValueName"))
                    if b:
                        ballots[x["VotePersonName"]] = b
                    else:
                        other.append(f"{x['VotePersonName']}: {x.get('VoteValueName')}")
                tally = lambda k: sum(1 for z in ballots.values() if z == k)
                result = it.get("EventItemPassedFlagName") or it.get("EventItemActionName") or ""
                body = [f"- Item: {it.get('EventItemMatterFile') or it.get('EventItemAgendaNumber') or ''}",
                        f"- Moved by {it['EventItemMover']}" + (f", seconded by {it['EventItemSeconder']}" if it.get("EventItemSeconder") else "") if it.get("EventItemMover") else "",
                        f"- Result: {result} ({tally('Yes')} yes, {tally('No')} no, {tally('Abstain')} abstain, {tally('Absent')} absent or excused)"]
                if other:
                    body.append("- Other ballot values (not counted): " + "; ".join(other))
                notes.append({"kind": "vote", "meeting_date": day(e.get("EventDate")), "meeting_type": e.get("EventBodyName", ""), "title": it.get("EventItemTitle") or it.get("EventItemMatterName") or "(no title)",
                              "item_ref": it.get("EventItemMatterFile") or "", "record_ref": f"legistar:{client}:{it['EventItemId']}", "source_url": e.get("EventInSiteURL") or site,
                              "result": result, "mover": it.get("EventItemMover") or "", "seconder": it.get("EventItemSeconder") or "",
                              "yes_n": tally("Yes"), "no_n": tally("No"), "abstain_n": tally("Abstain"), "absent_n": tally("Absent"), "ballots": ballots,
                              "body_md": "\n".join(x for x in body if x) + f"\n\n_Roll call as entered in Legistar, which can differ from the minutes. Checked {collected}._"})
                rows.append(f"| {day(e.get('EventDate'))} | {cell(e.get('EventBodyName'))} | {cell(it.get('EventItemMatterFile'))} | {cell(it.get('EventItemTitle'))} | {cell(result)} | {len(ballots)} |")
        head = "| Date | Body | File | Item | Result | Ballots |\n|---|---|---|---|---|---|\n"
        originals.append({"filename": "votes.json", "text": json.dumps({"events": c["events"], "eventitems": c["eventitems"], "votes": c["votes"]}, indent=1, sort_keys=True)})
        n = len(notes)
    else:
        raise SystemExit("mode must be events, matters or votes")
    base["content_md"] = f"# {base['title']}\n\nSource: {site} (public, via the Legistar Web API). Collected {collected}. {n} record(s).\n\n" + head + "\n".join(rows) + "\n"
    base["originals"] = originals
    doc = {"evidence": base, "facts": [], "board_notes": notes}
    if a.get("body") and not str(a["body"]).isdigit():
        doc["board"] = {"name": a["body"]}
    return doc

def main():
    a = json.load(sys.stdin)
    if a.get("mode") not in ("events", "matters", "votes"):
        raise SystemExit("mode must be events, matters or votes")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", a.get("client") or ""):
        raise SystemExit("client must be the Legistar client slug, such as seattle")
    a["since"] = a.get("since") or (dt.date.today() - dt.timedelta(days=90)).isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a["since"]):
        raise SystemExit("since must be YYYY-MM-DD")
    cap = {"votes": (10, 50), "matters": (25, 100)}.get(a["mode"], (10, 50))
    a["limit"] = max(1, min(int(a.get("limit") or cap[0]), cap[1]))
    c = json.load(open(a["fixture"])) if a.get("fixture") else collect(a)
    c["client"], c["mode"] = a["client"], a["mode"]; c.setdefault("since", a["since"])
    print(json.dumps(build(c, a, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
