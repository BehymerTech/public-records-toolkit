#!/usr/bin/env python3
"""Ohio educator profile connector. stdin: {"state_id": "..." | "state_ids": "A, B, C", "fixture": "optional/path.json"}; stdout: connector JSON.
One ID gives one evidence item as before; a list (up to 150) gives one evidence item holding every profile found, so a watch list is one scheduled run.
Standard library only. Network calls are spaced 1 s apart. SSN and contact details are dropped; only the birth year is kept, for deconfliction."""
import datetime as dt, json, sys, time, urllib.parse, urllib.request
from pathlib import Path

BASE = "https://core.ode.state.oh.us/CORE4/ODE.CORE.Lic.Profile.Public.UI"
DROP = {"SSN", "SSN4", "Emails", "Phones", "Addresses", "PrimaryAddress", "PrimaryEmail", "PrimaryPhone", "PhoneNumber"}

def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items() if k not in DROP}
    if isinstance(o, list):
        return [clean(x) for x in o]
    return o

def get(path, **params):
    time.sleep(1.0)
    url = f"{BASE}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "public-records-toolkit connector oh-educator-core"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)

def pull(state_id):
    people = clean(get("api/persons/search", stateID=state_id).get("PerList") or [])
    if not people:
        raise SystemExit(f"no educator with state ID {state_id}")
    p = people[0]
    uuid = p["UUID"]
    out = {"person": p, "profile_url": f"{BASE}/Print/EducatorSummary?stateId={state_id}"}
    for k, (path, prm) in {
        "credentials": ("API/Credentials", dict(uuid=uuid, loadall="true")),
        "assignments": ("api/Assignment", dict(stateId=state_id)),
        "discipline": (f"api/PublicDiscipline/GetPublicDisciplineStatus/{state_id}", {}),
    }.items():
        try:
            out[k] = clean(get(path, **prm))
        except Exception as e:
            out[k] = {"error": str(e)}
    return out

def day(x):
    return (x or "")[:10]

def credentials(c):
    return (c.get("credentials") or {}).get("MyCredentials") or []

def assignments(c):
    return ((c.get("assignments") or {}).get("Assignment") or {}).get("EducatorAssignments") or []

def gaps(c):
    spans = [(day(x.get("IssueDate")), day(x.get("ExpirationDate"))) for x in credentials(c)]
    out = []
    for y in sorted({str(a.get("SchoolYear")) for a in assignments(c) if a.get("SchoolYear")}):
        start, end = f"{int(y) - 1}-07-01", f"{y}-06-30"
        if not any(i and i <= end and (not e or e >= start) for i, e in spans):
            out.append(y)
    return out

def build(c, collected):
    p = c["person"]
    sid = p["StateID"]
    name = f"{p.get('LastName')}, {p.get('FirstName')}" + (f" {p['MiddleName']}" if p.get("MiddleName") else "")
    disc = c.get("discipline") or {}
    facts = []
    def add(field, value, note="", date=None, ref=""):
        facts.append({"entity_type": "Person", "name": name, "state_id": sid, "field": field, "value": value, "note": note, "date": date, "record_ref": ref})
    year = (day(p.get("BirthDate")) or str(p.get("BirthYear") or ""))[:4]          # keep the year only; the full date is not stored
    if year.isdigit():
        add("birth_year", year, "year only; for telling same-name people apart, not a matching key")
    for x in credentials(c):
        fields = ", ".join(t.get("Name", "") for t in x.get("TeachingFields") or [])
        add("credential", x.get("Title", ""), f"fields: {fields}; issued {day(x.get('IssueDate'))}; expires {day(x.get('ExpirationDate'))}; status {x.get('PublicStatus') or x.get('Status')}",
            day(x.get("IssueDate")) or None, f"cred:{x.get('Title')}:{day(x.get('IssueDate'))}")
    for a in assignments(c):
        add("assignment", f"{a.get('PositionTitle')} at {a.get('BuildingTitle')} ({a.get('DistrictTitle')})", f"school year {a.get('SchoolYear')}", None, f"sy{a.get('SchoolYear')}")
    add("public_discipline", "yes" if disc.get("HasPublicDiscipline") else "none shown", disc.get("PublicDisciplineRedirectUrl", ""))
    for y in gaps(c):
        add("license_gap", y, "assignment year with no credential valid in that fiscal year", None, f"gap:{y}")
    lines = [f"# Ohio educator profile: {name} ({sid})", "",
             f"Source: state educator public profile, {c['profile_url']}. Tier T1. Collected {collected}.", "",
             f"Birth year on the public profile: {(day(p.get('BirthDate')) or str(p.get('BirthYear') or ''))[:4] or 'n/a'} (deconfliction only; the full date is not kept).",
             f"**Public discipline:** {'YES' if disc.get('HasPublicDiscipline') else 'none shown'}"]
    if gaps(c):
        lines.append(f"**Flag:** assignment year(s) with no credential valid in that fiscal year: {', '.join(gaps(c))}")
    lines += ["", "## Credentials", "| Title | Issued | Expires | Status |", "|---|---|---|---|"]
    lines += [f"| {x.get('Title')} | {day(x.get('IssueDate'))} | {day(x.get('ExpirationDate'))} | {x.get('PublicStatus') or x.get('Status')} |" for x in credentials(c)]
    lines += ["", "## Assignments", "| School year | District | Building | Position |", "|---|---|---|---|"]
    lines += [f"| {a.get('SchoolYear')} | {a.get('DistrictTitle')} | {a.get('BuildingTitle')} | {a.get('PositionTitle')} |" for a in assignments(c)]
    return {"evidence": {"title": f"Ohio educator profile {name} {sid}", "type": "document", "tier": "T1", "source_location": c["profile_url"],
                         "collected": collected, "content_md": "\n".join(lines) + "\n",
                         "originals": [{"filename": f"profile-{sid}.json", "text": json.dumps(c, indent=1, sort_keys=True)}]},
            "facts": facts}

MAX_BATCH = 150            # about 4 requests a person at 1 s each: keep one run to roughly ten minutes

def ids_of(args):
    raw = " ".join(str(args.get(k) or "") for k in ("state_id", "state_ids"))
    out, seen = [], set()
    for x in raw.replace(",", " ").split():
        if x not in seen:
            seen.add(x); out.append(x)
    return out

def load(args, sid):
    fx = args.get("fixture")
    if fx and Path(fx).is_dir():                         # batch tests: one fixture file per ID
        return clean(json.load(open(Path(fx) / f"profile-{sid}.json")))
    if fx:
        return clean(json.load(open(fx)))
    return pull(sid)

def main():
    args = json.load(sys.stdin)
    ids = ids_of(args)
    if not ids:
        raise SystemExit("give a state_id, or state_ids (a list separated by commas or spaces)")
    today = dt.date.today().isoformat()
    if len(ids) == 1:
        print(json.dumps(build(load(args, ids[0]), today)))
        return
    if len(ids) > MAX_BATCH:
        raise SystemExit(f"at most {MAX_BATCH} state IDs per run; split the list")
    parts, missing = [], []
    for sid in ids:
        try:
            parts.append(build(load(args, sid), today))
        except (SystemExit, OSError) as e:               # an ID with no public profile does not stop the batch
            missing.append(f"{sid}: {e}")
    if not parts:
        raise SystemExit("none of the state IDs has a public profile: " + "; ".join(missing))
    md = [f"# Ohio educator profiles ({len(parts)} of {len(ids)} found)", "", f"Source: state educator public profiles. Tier T1. Collected {today}.", ""]
    if missing:
        md += ["Not found: " + "; ".join(missing), ""]
    for p in parts:
        md += ["---", "", p["evidence"]["content_md"]]
    print(json.dumps({"evidence": {"title": f"Ohio educator profiles {ids[0]} and {len(ids) - 1} more"[:150], "type": "document", "tier": "T1", "source_location": BASE, "collected": today,
                                   "content_md": "\n".join(md), "originals": [o for p in parts for o in p["evidence"]["originals"]]},
                      "facts": [f for p in parts for f in p["facts"]]}))

if __name__ == "__main__":
    main()
