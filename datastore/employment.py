"""Employment and board membership, derived from the records already in the case, so tags can follow who works for (or sits on the board of) an organization.

    <case>/config/employers.yaml
        employers:
          - entity: Example City Schools          # the organization (created if it is new)
            aliases: [Example Public Schools]     # other names it goes by; recorded as aliases of that entity
            current_within_days: 540              # evidence newer than this means current; older means former
            signals:                              # what counts as evidence that a person works for it
              - {field: pay_event}                                   # a pay record (its date)
              - {field: assignment, matches: 'Example City', date_from_text: '\\((\\d{4})\\)'}   # a state assignment; the year in the text
              - {field: employment, matches: 'Example City', span: true, self_reported: true,      # a job a person listed for themselves (LinkedIn, a resume)
                 exclude: 'Board Member|Trustee'}                    # ...but not a seat on the organization's board: that is not employment
        boards:
          - entity: Example School Board          # a board entity; members are the names on its recorded roll calls
            current_within_days: 400

A signal with `exclude` skips records whose text matches it (e.g. a board seat a person listed as a job). A signal with `span: true` reads the date from a value that ends "(Jul 2026 – present)" or "(Feb 2017 – Oct 2024)": the end month, or today for "present". A signal with
`self_reported: true` is what a person said about themselves: the link is marked self_reported unless a signal that is not self-reported agrees (current or former).

For each person with a signal this writes one link: `employed by` (latest evidence within the window) or `formerly employed by` (older), from the
person to the organization; for boards `board member of` or `former board member of`. The basis states the latest evidence ("no record since" is
not a claim that they left). Links are marked auto:employment and are the only ones this module ever changes or removes, so a link you added by
hand is left alone and is not duplicated. Evidence with no date is ignored. A board member's name must match exactly one Person; a name that
matches several is skipped and reported, never guessed.

apply(con, rules) returns a report; refresh(con, case_dir) loads the rules and applies them. It runs after every connector run, before the tags.
"""
import datetime, re
from pathlib import Path
import yaml

from . import store

AUTO = "auto:employment"
EMPLOYED, FORMER, MEMBER, FORMER_MEMBER = "employed by", "formerly employed by", "board member of", "former board member of"
ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")

class RuleError(ValueError):
    pass

def load_rules(case_dir):
    p = Path(case_dir) / "config" / "employers.yaml"
    if not p.exists():
        return {"employers": [], "boards": []}
    d = yaml.safe_load(p.read_text()) or {}
    return validate(d)

def validate(d):
    if not isinstance(d, dict):
        raise RuleError("employers.yaml must be a mapping with employers: and/or boards:")
    out = {"employers": [], "boards": []}
    for e in d.get("employers") or []:
        if not isinstance(e, dict) or not str(e.get("entity", "")).strip():
            raise RuleError("each employer needs an entity name")
        sigs = []
        for s in e.get("signals") or []:
            if not isinstance(s, dict) or not s.get("field"):
                raise RuleError(f"{e['entity']}: each signal needs a field")
            for k in ("matches", "date_from_text", "exclude"):
                if k in s:
                    try:
                        re.compile(str(s[k]))
                    except re.error as x:
                        raise RuleError(f"{e['entity']}: bad pattern in {k}: {x}")
            sigs.append({**{k: s[k] for k in ("field", "matches", "date_from_text", "exclude") if k in s}, **{k: bool(s[k]) for k in ("span", "self_reported") if k in s}})
        if not sigs:
            raise RuleError(f"{e['entity']}: give at least one signal")
        out["employers"].append({"entity": str(e["entity"]).strip(), "aliases": [str(a).strip() for a in e.get("aliases") or [] if str(a).strip()],
                                 "days": max(1, int(e.get("current_within_days", 540))), "signals": sigs})
    for b in d.get("boards") or []:
        if not isinstance(b, dict) or not str(b.get("entity", "")).strip():
            raise RuleError("each board needs an entity name")
        out["boards"].append({"entity": str(b["entity"]).strip(), "days": max(1, int(b.get("current_within_days", 400)))})
    return out

def find_org(con, name):
    r = con.execute("SELECT id FROM entities WHERE type='Business' AND name=?", (name,)).fetchone()
    if r:
        return r[0]
    key = store.normalize_name(store.norm(name))[1]
    r = con.execute("SELECT a.entity_id FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type='Business' AND a.alias_key=?", (key,)).fetchone()
    return r[0] if r else None

def _date(value, spec_date, rx):
    if spec_date:
        m = ISO.match(str(spec_date))
        if m and 1900 < int(m.group(1)) < 2200:
            try:
                return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
    if rx:
        m = re.search(rx, value or "")
        if m:
            y = int(m.group(1))
            if 1900 < y < 2200:
                return datetime.date(y, 6, 30)             # a school year written as one year: mid-year is the safest single date
    return None

SPAN = re.compile(r"\((?:[A-Za-z]{3} \d{4}|\d{4}) [\u2013-] (present|([A-Za-z]{3}) (\d{4}))\)\s*$", re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

def _span_end(value, today):
    """The latest date a '... (Feb 2017 \u2013 Oct 2024)' job text supports: the last day of the end month, or today for 'present'."""
    m = SPAN.search(value or "")
    if not m:
        return None
    if m.group(1).lower() == "present":
        return today
    mo = MONTHS.get(m.group(2).lower())
    if not mo:
        return None
    y = int(m.group(3))
    return (datetime.date(y + (mo == 12), mo % 12 + 1, 1) - datetime.timedelta(days=1))

def _set_link(con, person, org, kind, other, basis, today, status="confirmed"):
    """Make `person -kind-> org` the only auto link between them. Returns 1 when something changed."""
    mine = con.execute("SELECT id, kind, basis FROM links WHERE a_entity_id=? AND b_entity_id=? AND note=?", (person, org, AUTO)).fetchall()
    if con.execute("SELECT 1 FROM links WHERE a_entity_id=? AND b_entity_id=? AND kind IN (?,?) AND note!=?", (person, org, kind, other, AUTO)).fetchone():
        for lid, _, _ in mine:                             # you recorded this by hand: keep yours, drop ours
            con.execute("DELETE FROM links WHERE id=?", (lid,))
        return 0
    same = [m for m in mine if m[1] == kind]
    changed = 0
    for lid, k, _ in mine:
        if k != kind:
            con.execute("DELETE FROM links WHERE id=?", (lid,)); changed = 1
    if same:
        if same[0][2] != basis or con.execute("SELECT status FROM links WHERE id=?", (same[0][0],)).fetchone()[0] != status:
            con.execute("UPDATE links SET basis=?, status=? WHERE id=?", (basis, status, same[0][0])); changed = 1
        return changed
    con.execute("INSERT INTO links(id,a_entity_id,b_entity_id,kind,status,basis,note,created) VALUES (?,?,?,?,?,?,?,?)",
                (store.new_id(), person, org, kind, status, basis, AUTO, today))
    return 1

def apply(con, rules, today=None):
    from . import tags
    con.create_function("regexp", 2, tags._regexp)
    today = today or datetime.date.today()
    rep = {"employers": {}, "boards": {}, "skipped": []}
    for e in rules.get("employers", []):
        org = find_org(con, e["entity"]) or store.named(con, "Business", e["entity"])
        for a in e["aliases"]:
            store.add_alias(con, org, a, source="config", source_ref="employers.yaml")
        last, hard = {}, {}
        for s in e["signals"]:
            q, args = "SELECT f.entity_id, f.value, f.date FROM facts f JOIN entities p ON p.id=f.entity_id WHERE p.type='Person' AND f.field=?", [s["field"]]
            if "matches" in s:
                q += " AND regexp(?, f.value)"; args.append(s["matches"])
            if "exclude" in s:
                q += " AND NOT regexp(?, f.value)"; args.append(s["exclude"])
            for pid, value, fdate in con.execute(q, args).fetchall():
                d = (_span_end(value, today) if s.get("span") else None) or _date(value, fdate, s.get("date_from_text"))
                if d and (pid not in last or d > last[pid]):
                    last[pid] = d
                if d and not s.get("self_reported") and (pid not in hard or d > hard[pid]):
                    hard[pid] = d
        cutoff = today - datetime.timedelta(days=e["days"])
        cur = fmr = changed = 0
        for pid, d in last.items():
            now_current = d >= cutoff
            agreed = pid in hard and ((hard[pid] >= cutoff) == now_current)          # a record that is not self-reported says the same thing
            st = "confirmed" if agreed else "self_reported"
            note = "" if agreed else " (self-reported only: LinkedIn or a resume, no pay or state record agrees)"
            if now_current:
                changed += _set_link(con, pid, org, EMPLOYED, FORMER, f"{e['entity']}: latest record {d.isoformat()} (a {s_names(e)} record, within {e['days']} days){note}", today.isoformat(), st); cur += 1
            else:
                changed += _set_link(con, pid, org, FORMER, EMPLOYED, f"{e['entity']}: latest record {d.isoformat()}, none since (older than {e['days']} days; this does not say when or whether they left){note}", today.isoformat(), st); fmr += 1
        for (pid,) in con.execute("SELECT DISTINCT a_entity_id FROM links WHERE b_entity_id=? AND note=? AND kind IN (?,?)", (org, AUTO, EMPLOYED, FORMER)).fetchall():
            if pid not in last:                            # the evidence is gone (a fact was deleted): the derived link goes too
                con.execute("DELETE FROM links WHERE a_entity_id=? AND b_entity_id=? AND note=?", (pid, org, AUTO)); changed += 1
        rep["employers"][e["entity"]] = {"current": cur, "former": fmr, "changed": changed}
    import json
    for b in rules.get("boards", []):
        org = find_org(con, b["entity"])
        if org is None:
            rep["skipped"].append(f"board {b['entity']!r} does not exist yet"); continue
        last = {}
        for ballots, d in con.execute("SELECT ballots_json, meeting_date FROM board_notes WHERE board_id=? AND kind='vote' AND ballots_json!=''", (org,)).fetchall():
            try:
                names = json.loads(ballots).keys()
            except ValueError:
                continue
            dd = _date("", d, None)
            for n in names:
                if dd and (n not in last or dd > last[n]):
                    last[n] = dd
        cutoff = today - datetime.timedelta(days=b["days"])
        cur = fmr = changed = ambiguous = 0
        seen = set()
        for name, d in last.items():
            ids = store.persons_named(con, name)
            if len(ids) > 1:
                ambiguous += 1; rep["skipped"].append(f"{name}: several people have this name; not linked to {b['entity']}"); continue
            pid = ids[0] if ids else store.person(con, name, "", "", "", "employment")[0]
            seen.add(pid)
            if d >= cutoff:
                changed += _set_link(con, pid, org, MEMBER, FORMER_MEMBER, f"{b['entity']}: on the roll call of {d.isoformat()}", today.isoformat()); cur += 1
            else:
                changed += _set_link(con, pid, org, FORMER_MEMBER, MEMBER, f"{b['entity']}: last on a roll call {d.isoformat()}", today.isoformat()); fmr += 1
        for (pid,) in con.execute("SELECT DISTINCT a_entity_id FROM links WHERE b_entity_id=? AND note=? AND kind IN (?,?)", (org, AUTO, MEMBER, FORMER_MEMBER)).fetchall():
            if pid not in seen:
                con.execute("DELETE FROM links WHERE a_entity_id=? AND b_entity_id=? AND note=?", (pid, org, AUTO)); changed += 1
        rep["boards"][b["entity"]] = {"current": cur, "former": fmr, "changed": changed, "ambiguous": ambiguous}
    return rep

def s_names(e):
    return "/".join(sorted({s["field"] for s in e["signals"]}))

def refresh_and_tag(con, case_dir):
    """What every enrichment path calls: derive employment links, then recompute tags (rules may use `link: {to: ...}`). Returns tags.apply's report,
    with the employment report under "employment"."""
    from . import tags
    from . import addresses
    emp = refresh(con, case_dir)
    try:
        addr = addresses.tidy(con)
    except Exception as e:                                           # a problem here must not stop the tags
        addr = {"problem": str(e)[:200]}
    # The address and business checks below can wait on the network (Census geocoder, county sites, the IRS list, CharityAPI). Commit what is done so far,
    # and again after each check, so the database is not held locked while they wait: a click in the UI (Accept all, a status change) must not time out.
    con.commit()
    try:
        from . import addrflow
        county = addrflow.auto(con, case_dir)                          # a new Address starts the address workflow (never writes facts itself: it proposes in Triage)
    except Exception as e:
        county = {"problem": str(e)[:200]}
    con.commit()
    try:
        from . import bizflow
        biz = bizflow.auto(con, case_dir)                              # a new Business is checked against the IRS revocation list and CharityAPI (proposes in Triage, quiet when nothing matches)
    except Exception as e:
        biz = {"problem": str(e)[:200]}
    con.commit()
    done = tags.apply(con, tags.load_rules(case_dir))
    try:
        from . import duplicates
        done["duplicates"] = duplicates.refresh(con)
    except Exception as e:                                           # likewise: a problem finding duplicates must not fail the run
        done["duplicates"] = {"problem": str(e)[:200]}
    done["employment"] = emp
    done["addresses"] = addr
    done["address_workflow"] = county
    done["business_workflow"] = biz
    if emp.get("problem"):
        done["problems"] = list(done.get("problems", [])) + ["employers.yaml: " + emp["problem"]]
    return done

def refresh(con, case_dir):
    """Load config/employers.yaml (if any) and apply it. Returns the report, or {} when there is no file or it has a problem (reported as 'problem')."""
    try:
        rules = load_rules(case_dir)
    except (RuleError, yaml.YAMLError, ValueError) as e:
        return {"problem": str(e)[:300]}
    if not rules["employers"] and not rules["boards"]:
        return {}
    return apply(con, rules)
