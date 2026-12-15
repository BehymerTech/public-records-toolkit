"""Tax-exempt status lifecycle for a Business: listed, revoked, reinstated, no longer listed. Standard library only.

    business added (or "Check tax-exempt status" on its page)
      1. IRS Automatic Revocation of Exemption list   by the business's EIN when the case holds one, else by its name (corporate endings such as Inc, LLC, Corp and
                                   punctuation are ignored; the name must otherwise be the same). The list (about 48 MB, every revocation since 2010) is kept in the case and the IRS is
                                   asked only whether it changed (ETag), as the us-irs-auto-revocation connector does.
      2. CharityAPI.org            when its key is set (Settings, API tokens): the same name (or the EIN) among the nonprofits the IRS lists as currently exempt.
      3. propose, for review       a match is saved as an evidence item and ONE Triage task (BIZ-n) holds the findings as changes to accept or dismiss: the EIN and dates as
                                   facts and, for a revocation, a finding in the register. Nothing is added to the case until a person accepts it.

Only the IRS's own name for an organization (or its EIN) attaches a list row to a business. A row that names the business only in its secondary (care-of / sort)
name is usually a chapter, branch or club operating AT it ("PSI CHI ... | RIVERTON STATE UNIVERSITY"), and a row whose own name contains the business's whole name is a
related organization ("... UNIVERSITY FOUNDATION"). Neither is attached: they are saved as candidates (business_candidates) and one Triage task asks a person which record
each belongs to: this business, another record (an existing one or a new business named as the IRS lists it, linked to this one), or none.

Run automatically it is quiet unless a source matches: no match writes only a row in business_workflow (the state each check saw), so it is not repeated. A match by
name is a lead (a different organization can share a name); the proposals say so.

The whole life is followed, not just the first look. When the IRS list changes (its ETag, asked about at most once a day) every business is checked again in one pass, and a task
opens only for a CHANGE: none -> listed or revoked, listed -> revoked, revoked -> reinstated, listed -> no longer listed. The dates become dated facts
(irs_exemption_event: recognized, revoked, posted, reinstated) so they plot on the timeline."""
import datetime as dt, importlib.util, json, os, re, sys, urllib.parse
from pathlib import Path
from . import enrich, store, triage

AUTO_LIMIT = 5
ENDINGS = {"INC", "INCORPORATED", "LLC", "LTD", "CORP", "CORPORATION", "CO", "COMPANY", "THE", "LP", "LLP"}
WHY = "from a public list; a business with the same name is not necessarily the same organization"
LIST_URL = "https://apps.irs.gov/pub/epostcard/data-download-revocation.zip"

def core(name):
    """A name as the IRS lists compare it: upper case, no punctuation, no corporate ending, no spaces."""
    return "".join(w for w in re.sub(r"[^A-Z0-9 ]", " ", str(name or "").upper()).split() if w not in ENDINGS)

def _load(connector):
    f = Path(__file__).resolve().parents[1] / "connectors" / "us" / connector / "fetch.py"
    sp = importlib.util.spec_from_file_location("bizflow_" + connector.replace("-", "_"), f)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m

def _ensure(con):
    con.execute("CREATE TABLE IF NOT EXISTS business_workflow (entity_id TEXT PRIMARY KEY, status TEXT NOT NULL, checked TEXT NOT NULL DEFAULT '', ev_id TEXT NOT NULL DEFAULT '', "
                "action_id TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '')")
    have = {r[1] for r in con.execute("PRAGMA table_info(business_workflow)")}
    for c in ("revoked", "reinstated", "etag"):                       # what the last check saw, so the next one can tell what changed
        if c not in have:
            con.execute(f"ALTER TABLE business_workflow ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
    con.execute("CREATE TABLE IF NOT EXISTS business_candidates (id TEXT PRIMARY KEY, entity_id TEXT NOT NULL, ein TEXT NOT NULL, row TEXT NOT NULL, how TEXT NOT NULL, "
                "status TEXT NOT NULL DEFAULT 'open', target_entity_id TEXT NOT NULL DEFAULT '', action_id TEXT NOT NULL DEFAULT '', ev_id TEXT NOT NULL DEFAULT '', "
                "decided_by TEXT NOT NULL DEFAULT '', decided TEXT NOT NULL DEFAULT '', UNIQUE(entity_id, ein))")

def _info(con, eid):
    """(EIN digits or '', two-letter state or '') the case holds for a business."""
    ein = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='ein' LIMIT 1", (eid,)).fetchone()
    addr = " ".join(r[0] for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field IN ('address','standard_address','address_on_filing')", (eid,)))
    st = re.findall(r",\s*([A-Z]{2})\b\s*\d{5}", addr) or re.findall(r"\b([A-Z]{2})\s+\d{5}", addr)
    return (re.sub(r"\D", "", ein[0]) if ein else ""), (st[-1] if st else "")

def home_state(case_dir):
    """The case's home state: the one state its county sources (config/county-sources.yaml) are in, or '' when there are none or several.
    A business with no address on file is compared with list rows from this state only: without it, "Montgomery County" (Ohio) matched an
    organization of that name in Texas, and every chapter in the country that names it in its care-of line became a candidate."""
    import yaml
    f = Path(case_dir) / "config" / "county-sources.yaml"
    try:
        srcs = (yaml.safe_load(f.read_text()) or {}).get("sources") or [] if f.exists() else []
    except (OSError, yaml.YAMLError):
        return ""
    states = {str(x.get("state") or "").strip().upper() for x in srcs if isinstance(x, dict) and x.get("state")}
    return states.pop() if len(states) == 1 else ""

SECONDARY = "named only in the IRS secondary (care-of) name: usually a chapter, branch or group operating at or named after it"
CONTAINS = "the IRS name contains this business's whole name: a related organization (a foundation, alumni group, booster club)"
MIN_CONTAINS = 10                                                    # a short name ("ABC") is inside too many others to be a useful lead
MAX_CANDIDATES = 15

def _contains(hay, needle):
    """True when the words of `needle` appear together in `hay` (both upper-cased, punctuation as spaces)."""
    w = lambda x: " " + " ".join(re.sub(r"[^A-Z0-9 ]", " ", str(x or "").upper()).split()) + " "
    return bool(needle) and w(needle) in w(hay)

def revocations(case_dir, targets, download=None):
    """({business id: (latest list row attached, matched by EIN)}, list date, note, {business id: [(row, how)] candidates}) for targets [(id, name, ein, state)].
    One pass over the list rows. Attached: same EIN, or the same name as the IRS's primary name (and the same state when both are known). Candidates: see SECONDARY, CONTAINS."""
    m = _load("irs-auto-revocation")
    cache = Path(case_dir) / "datastore" / "cache" / "us-irs-auto-revocation"
    try:
        raw, modified, note = (download or m.download)(str(cache))
    except (SystemExit, OSError) as e:
        zf = cache / "revocation.zip"                                  # the IRS cannot be reached: the copy kept in the case still answers
        if not zf.exists():
            raise RuntimeError(f"the IRS revocation list could not be fetched ({e}) and no copy is kept yet")
        raw, modified, note = zf.read_bytes(), "", "saved copy (the IRS could not be reached)"
    by_ein = {t[2]: t[0] for t in targets if t[2]}
    by_core = {}
    for eid, name, ein, st in targets:
        if core(name):
            by_core.setdefault(core(name), []).append((eid, st))
    phrases = [(eid, " ".join(re.sub(r"[^A-Z0-9 ]", " ", name.upper()).split()), st) for eid, name, ein, st in targets if len(core(name)) >= MIN_CONTAINS]
    out, cands = {}, {}
    same_state = lambda st, r: not st or not r["state"] or st == r["state"].upper()
    for r in m.rows_of(raw):
        e = m.digits(r["tin"])
        hit = [by_ein[e]] if e in by_ein else [eid for eid, st in by_core.get(core(r["name"]), []) if same_state(st, r)]
        for eid in hit:
            n = m.normalize(r)
            if eid not in out or n["irs_revocation_date"] > out[eid][0]["irs_revocation_date"]:
                out[eid] = (n, e in by_ein)
        if hit:
            continue
        for eid, st in by_core.get(core(r["sort_name"]), []):
            if same_state(st, r):
                cands.setdefault(eid, {})[e] = (m.normalize(r), SECONDARY)
        for eid, phrase, st in phrases:
            if e not in cands.get(eid, {}) and same_state(st, r) and (_contains(r["name"], phrase) or _contains(r["sort_name"], phrase)):
                cands.setdefault(eid, {})[e] = (m.normalize(r), SECONDARY if _contains(r["sort_name"], phrase) and not _contains(r["name"], phrase) else CONTAINS)
    cands = {eid: sorted(v.values(), key=lambda x: (x[1] != SECONDARY, x[0]["name"]))[:MAX_CANDIDATES] for eid, v in cands.items()}
    return out, modified, note, cands

def charity(case_dir, targets, api=None):
    """({business id: normalized record} for businesses CharityAPI.org lists as currently exempt, why nothing was asked)."""
    from runner import connector, secrets
    m = _load("charityapi")
    if api is None:
        spec = connector.load(Path(__file__).resolve().parents[1] / "connectors" / "us" / "charityapi")
        key = secrets.env_for(case_dir, spec).get("CHARITYAPI_KEY", "").strip()
        if not key or key.startswith("test-"):
            return {}, "no CharityAPI key"
        api = m.Api(key)
        try:
            m.canary(api)
        except SystemExit as e:
            return {}, str(e)[:120]
    out = {}
    for eid, name, ein, st in targets:
        if ein:
            d = (api.get("/api/organizations/" + ein) or {}).get("data")
            rows = [d] if isinstance(d, dict) else []
        elif len(name) >= 3:
            rows = (api.get("/api/organizations/search/" + urllib.parse.quote(name, safe=""), {"state": st} if st else None) or {}).get("data") or []
        else:
            rows = []
        for r in rows:
            if isinstance(r, dict) and r.get("ein") and (ein or core(r.get("name")) == core(name)):
                out[eid] = m.normalize(r)
                break
    return out, ""

def _save_evidence(con, case_dir, name, lines):
    from runner import run as runner
    from . import ingest
    text = "\n".join([f"Tax-exempt status lookup for {name}", ""] + lines) + "\n"
    title = f"Tax-exempt status lookup: {name}"
    doc = {"evidence": {"title": title[:150], "type": "records-api", "tier": "T1", "source_location": LIST_URL, "originals": [{"filename": "lookup.txt", "text": text}],
                        "text": [{"filename": "lookup.txt", "text": text}], "content_md": f"# {title}\n\n" + "\n".join("- " + x for x in lines)}}
    ev_id, folder, meta = runner.write_evidence(case_dir, {"tier": "T1", "id": "workflow-business-exemption"}, doc, {"business": name})
    ingest.record_evidence(con, case_dir, ev_id, folder, meta, doc["evidence"]["content_md"], doc["evidence"]["text"], ["lookup.txt"], connector="workflow-business-exemption", inputs={"business": name})
    return ev_id


LABELS = {"none": "not on either list", "listed": "listed as currently tax-exempt", "revoked": "exemption revoked", "reinstated": "exemption reinstated", "delisted": "no longer listed as tax-exempt"}

def _task(con, eid, name, ev_id, title, next_step):
    n = con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='business-workflow'").fetchone()[0] + 1
    aid = store.new_id()
    con.execute("INSERT INTO actions(id,ref,kind,title,subject_entity_id,sent_date,status,status_text,status_basis,next_step,source_evidence,updated,loaded_from,ai_class,ai_class_basis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, f"BIZ-{n}", "follow_up", title[:300], eid, store.today(), "new", "Business workflow", "manual", next_step[:500], ev_id, store.today(), "business-workflow", "human", "manual"))
    return aid

def _state(n, c, prev, asked_ein):
    if n:
        return "reinstated" if n["irs_reinstatement_date"] else "revoked"
    if c:
        return "listed"
    return "delisted" if prev == "listed" and asked_ein else ("none" if prev in (None, "none") else prev)

def _event(eid, name, text, day):
    return ("fact", {"entity": eid, "field": "irs_exemption_event", "value": text, "date": day, "entity_name": name}, f"Add to {name}: {text} ({day})")

def run(con, case_dir, entity_id, actor="", manual=False, download=None, api=None):
    """Check one Business now. Returns {status, ev_id, action_id, proposed, changed}. `download` replaces the IRS download and `api` the CharityAPI client (tests)."""
    return _run_many(con, case_dir, [entity_id], actor, manual, download, api)[entity_id]

def _run_many(con, case_dir, ids, actor="", manual=False, download=None, api=None, names=True):
    _ensure(con)
    targets, home = [], home_state(case_dir)
    for eid in ids:
        r = con.execute("SELECT name, type FROM entities WHERE id=?", (eid,)).fetchone()
        if r is None or r[1] != "Business":
            raise ValueError("the tax-exempt workflow runs on a Business record")
        ein, st = _info(con, eid)
        targets.append((eid, r[0], ein, st or home))
    rev, modified, note, cands = revocations(case_dir, targets, download)
    etag = _etag(case_dir)
    asked = [t for t in targets if names or t[2]]                      # a name search for every business would spend the API's hourly allowance
    ch, ch_note = charity(case_dir, asked, api)
    out = {}
    for eid, name, ein, st in targets:
        picks = _candidates(con, case_dir, eid, name, cands.get(eid, []), actor, note)
        prev = con.execute("SELECT status, revoked, reinstated, checked FROM business_workflow WHERE entity_id=?", (eid,)).fetchone()
        n, by_ein = rev.get(eid, (None, False))
        c = ch.get(eid)
        state = _state(n, c, prev[0] if prev else None, bool(ein) and not ch_note)
        rv, ri = (n["irs_revocation_date"], n["irs_reinstatement_date"]) if n else ("", "")
        same = prev is not None and prev[0] == state and (prev[1], prev[2]) == (rv, ri)
        if same or (prev is None and state == "none"):
            con.execute("INSERT OR REPLACE INTO business_workflow(entity_id,status,checked,ev_id,action_id,note,revoked,reinstated,etag) SELECT ?,?,?,COALESCE((SELECT ev_id FROM business_workflow WHERE entity_id=?),''),"
                        "COALESCE((SELECT action_id FROM business_workflow WHERE entity_id=?),''),?,?,?,?", (eid, state, store.today(), eid, eid, ch_note[:300], rv, ri, etag))
            out[eid] = {"status": state, "ev_id": "", "action_id": "", "proposed": 0, "changed": False, "candidates": picks}
            continue
        how = "matched by EIN" if by_ein or ein else "matched by name"
        lines = []
        if n:
            lines.append(f"IRS Automatic Revocation of Exemption list ({how}): {n['name']} (EIN {n['ein'][:2]}-{n['ein'][2:]}) exemption revoked effective {n['irs_revocation_date']}, "
                         f"posted {n['irs_revocation_posted'] or 'date not given'}" + (f", reinstated {n['irs_reinstatement_date']}." if n["irs_reinstatement_date"] else ", not reinstated on the list."))
        if c:
            lines.append(f"CharityAPI.org ({how}): {c['name']} (EIN {c['ein'][:2]}-{c['ein'][2:]}) is listed as a current tax-exempt organization, NTEE {c['ntee_code'] or 'none'}, ruling {c['irs_ruling_year'] or 'none'}.")
        if state == "delisted":
            lines.append(f"CharityAPI.org lookup by EIN {ein[:2]}-{ein[2:]} on {store.today()}: no longer listed as a current tax-exempt organization (it was listed when last checked on {prev[3]}). "
                         "The IRS revocation list does not show an automatic revocation.")
        before = LABELS.get(prev[0], "") if prev else "first check"
        lines.append(f"Change since the last check: {before} -> {LABELS[state]}.")
        ev_id = _save_evidence(con, case_dir, name, lines + [f"Revocation list file: {note}."])
        titles = {"revoked": (f"Tax exemption revoked: {name}", "Accept or dismiss the proposed facts and the finding; check the match is the same organization"),
                  "reinstated": (f"Tax exemption reinstated: {name}", "Accept or dismiss the proposed facts; an earlier revocation finding may now be resolved"),
                  "listed": (f"Review tax-exempt listing for {name}", "Accept or dismiss the proposed facts; check the match is the same organization"),
                  "delisted": (f"No longer listed as tax-exempt: {name}", "Find out why (revoked outside the automatic list, merged, terminated) and accept or dismiss the proposed note")}
        aid = _task(con, eid, name, ev_id, *titles[state])
        src = n or c or {"ein": ein}
        props = []
        wanted = [("ein", src.get("ein", ""), lines[0]), ("irs_subsection", src.get("subsection") or src.get("irs_subsection") or "", lines[0])]
        if n:
            wanted += [("irs_revocation_date", rv, lines[0]), ("irs_revocation_posted", n["irs_revocation_posted"], lines[0]), ("irs_reinstatement_date", ri, lines[0])]
        if c:
            wanted += [("ntee_code", c["ntee_code"], lines[0]), ("irs_ruling_year", c["irs_ruling_year"], lines[0])]
        for field, value, q in wanted:
            if value and not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field=? AND value=?", (eid, field, value)).fetchone():
                props.append(("fact", {"entity": eid, "field": field, "value": value, "date": "", "entity_name": name}, f"Add to {name}: {field} = {value}", q))
        events = []
        if c and re.fullmatch(r"\d{6}", c["irs_ruling_year"] or ""):
            events.append((_event(eid, name, "recognized as tax-exempt (IRS ruling)", f"{c['irs_ruling_year'][:4]}-{c['irs_ruling_year'][4:]}-01"), lines[0]))
        if n:
            events.append((_event(eid, name, "exemption automatically revoked (no return or notice for three years)", rv), lines[0]))
            if n["irs_revocation_posted"]:
                events.append((_event(eid, name, "revocation posted to the IRS list", n["irs_revocation_posted"]), lines[0]))
            if ri:
                events.append((_event(eid, name, "exemption reinstated", ri), lines[0]))
        if state == "delisted":
            events.append((_event(eid, name, "no longer listed as a current tax-exempt organization", store.today()), lines[-2]))
        for (kind, payload, summary), q in events:
            if not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='irs_exemption_event' AND value=? AND date=?", (eid, payload["value"], payload["date"])).fetchone():
                props.append((kind, payload, summary, q))
        if state in ("revoked", "reinstated"):
            if state == "revoked":
                issue = f"IRS automatically revoked this organization's tax exemption effective {rv} (no return or notice filed three years in a row); no reinstatement on the list"
            else:
                issue = f"IRS reinstated this organization's tax exemption effective {ri}, after an automatic revocation effective {rv}"
            payload = {"entity": eid, "category": "tax-exempt-status", "entity_name": name, "issue": issue,
                       "detail": f"Posted to the IRS revocation list {n['irs_revocation_posted'] or 'date not given'}. The match was {how}; confirm it is the same organization. "
                                 + ("Revoked organizations are not eligible to receive tax-deductible contributions unless reinstated." if state == "revoked" else "An earlier revocation finding on this organization may now be resolved.")}
            props.append(("finding", payload, f"Finding (tax-exempt-status) on {name}: {'revoked ' + rv if state == 'revoked' else 'reinstated ' + ri}", lines[0]))
        got = 0
        for kind, payload, summary, quote in props:
            if enrich.twin(con, kind, payload) or con.execute("SELECT 1 FROM ai_enrichments WHERE action_id=? AND kind=? AND payload=?", (aid, kind, json.dumps(payload))).fetchone():
                continue
            con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,reason,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (store.new_id(), aid, kind, json.dumps(payload), summary[:300], "high" if (by_ein or ein) else "medium", ev_id, quote[:600], "proposed",
                         WHY if kind == "fact" else "findings are always approved by a person", store.today()))
            got += 1
        triage.log(con, aid, f"Tax-exempt workflow {'run by ' + actor if manual and actor else 'ran'}: {LABELS[state]}; {got} change(s) proposed from {ev_id}", actor or "workflow")
        con.execute("INSERT OR REPLACE INTO business_workflow(entity_id,status,checked,ev_id,action_id,note,revoked,reinstated,etag) VALUES (?,?,?,?,?,?,?,?,?)", (eid, state, store.today(), ev_id, aid, "", rv, ri, etag))
        out[eid] = {"status": state, "ev_id": ev_id, "action_id": aid, "proposed": got, "changed": True, "candidates": picks}
    return out

def _line(n, how):
    return (f"{n['name']}" + (f" (secondary name: {n['sort_name']})" if n.get("sort_name") else "") + f", EIN {n['ein'][:2]}-{n['ein'][2:]}, {n.get('address') or 'no address'}: "
            f"exemption revoked effective {n['irs_revocation_date']}" + (f", reinstated {n['irs_reinstatement_date']}" if n["irs_reinstatement_date"] else ", not reinstated") + f". Why it is listed here: {how}.")

def _candidates(con, case_dir, eid, name, found, actor, note):
    """Save list rows that name the business without being it, and open ONE Triage task for the new ones asking which record each belongs to. Rows already
    decided (or already waiting) are not raised again. Returns how many new candidates were raised."""
    new = [(n, how) for n, how in found if not con.execute("SELECT 1 FROM business_candidates WHERE entity_id=? AND ein=?", (eid, n["ein"])).fetchone()]
    if not new:
        return 0
    lines = [f"IRS Automatic Revocation of Exemption list: {len(new)} organization(s) that name {name} but are not attached to it, because the IRS does not list them under "
             f"its name or EIN. Each needs a person to say which record it belongs to.", ""] + ["- " + _line(n, how) for n, how in new]
    ev_id = _save_evidence(con, case_dir, name, lines + ["", f"Revocation list file: {note}."])
    aid = _task(con, eid, name, ev_id, f"Choose the record: IRS revocation list names {name} ({len(new)})",
                "For each organization, choose: this business, another record (or a new one, linked to this business), or not related. Open the business's Lookups tab.")
    for n, how in new:
        con.execute("INSERT INTO business_candidates(id,entity_id,ein,row,how,action_id,ev_id) VALUES (?,?,?,?,?,?,?)", (store.new_id(), eid, n["ein"], json.dumps(n), how, aid, ev_id))
    triage.log(con, aid, f"Tax-exempt workflow: {len(new)} organization(s) on the IRS list name {name} without being it; waiting for a person to choose the record", actor or "workflow")
    return len(new)

def candidates(con, entity_id):
    """The list rows that name a business without being attached to it: [{id, ein, row, how, status, target_entity_id, target_name, action_id, ev_id}]. Reads only."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='business_candidates'").fetchone():
        return []
    out = []
    for cid, ein, row, how, st, tgt, aid, ev in con.execute("SELECT id, ein, row, how, status, target_entity_id, action_id, ev_id FROM business_candidates WHERE entity_id=? ORDER BY status!='open', ein", (entity_id,)):
        tn = con.execute("SELECT name FROM entities WHERE id=?", (tgt,)).fetchone() if tgt else None
        out.append({"id": cid, "ein": ein, "row": json.loads(row), "how": how, "status": st, "target_entity_id": tgt, "target_name": tn[0] if tn else "", "action_id": aid, "ev_id": ev})
    return out

LINK_KIND = "affiliated organization (IRS list)"

def choose(con, case_dir, cand_id, choice, target="", create_name="", actor="", download=None, api=None):
    """A person's answer for one candidate. choice 'same': the row IS this business (its EIN is recorded and the business checked again, which proposes the dates and
    finding as usual); 'other': it belongs to `target` (an existing Business) or to a new Business named `create_name` (the IRS's name by default); its EIN is recorded
    there, that record is checked, and a link to this business is proposed; 'unrelated': set aside, never raised again. Returns {status, target_entity_id, check}."""
    _ensure(con)
    r = con.execute("SELECT entity_id, ein, row, status, action_id, ev_id FROM business_candidates WHERE id=?", (cand_id,)).fetchone()
    if r is None:
        raise ValueError("no such candidate")
    eid, ein, row, status, aid, ev = r
    if status != "open":
        raise ValueError("this one was already decided")
    n = json.loads(row)
    name = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()[0]
    quote = f"{n['name']}" + (f" (secondary name: {n['sort_name']})" if n.get("sort_name") else "")
    check, tgt = None, ""
    if choice == "same":
        tgt = eid
    elif choice == "other":
        if target:
            t = con.execute("SELECT type FROM entities WHERE id=?", (target,)).fetchone()
            if t is None or t[0] != "Business":
                raise ValueError("choose a business record")
            if target == eid:
                raise ValueError("that is this business: choose 'this business' instead")
            tgt = target
        else:
            tgt = store.named(con, "Business", (create_name or n["name"]).strip()[:200])
    elif choice != "unrelated":
        raise ValueError("choice must be same, other or unrelated")
    if tgt:
        have = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='ein'", (tgt,)).fetchall()
        if have and not any(re.sub(r"\D", "", v[0]) == ein for v in have):
            raise ValueError(f"that record already has a different EIN ({have[0][0]}); choose another")
        if not have:
            store.add_fact(con, tgt, "ein", ein, note=f"chosen by {actor or 'a person'} from the IRS revocation list ({quote})", evidence=ev, tier="T1", loaded_from="business-workflow")
        check = run(con, case_dir, tgt, actor=actor, manual=True, download=download, api=api)
        if tgt != eid:
            link = {"a": tgt, "b": eid, "kind": LINK_KIND, "a_name": store_name(con, tgt), "b_name": name}
            task = check.get("action_id") or aid
            if not enrich._link_exists(con, tgt, eid, LINK_KIND) and not enrich.twin(con, "link", link):
                con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,reason,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (store.new_id(), task, "link", json.dumps(link), f"Link {link['a_name']} to {name}: {LINK_KIND}", "medium", ev, quote[:600], "proposed",
                             "the IRS lists it under this business's name; chosen by a person", store.today()))
    con.execute("UPDATE business_candidates SET status=?, target_entity_id=?, decided_by=?, decided=? WHERE id=?", (choice, tgt, actor, store.today(), cand_id))
    said = {"same": f"is {name} itself", "other": f"belongs to {store_name(con, tgt) if tgt else ''}", "unrelated": "is not related"}[choice]
    triage.log(con, aid, f"{n['name']} (EIN {ein[:2]}-{ein[2:]}) {said}", actor or "workflow")
    if not con.execute("SELECT 1 FROM business_candidates WHERE action_id=? AND status='open'", (aid,)).fetchone():
        triage.set_status(con, aid, "complete", actor or "workflow", "every organization on the list has been placed")
    return {"status": choice, "target_entity_id": tgt, "check": check}

def store_name(con, eid):
    r = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()
    return r[0] if r else ""

def _etag(case_dir):
    try:
        return json.loads((Path(case_dir) / "datastore" / "cache" / "us-irs-auto-revocation" / "revocation.json").read_text()).get("etag", "")
    except (OSError, ValueError):
        return ""

def recheck(con, case_dir, download=None, api=None, force=False):
    """Check every Business already checked again, when the IRS list has changed since they were (its ETag differs) and at most once a day. One pass over the list;
    CharityAPI is asked only about businesses with an EIN. A task opens only for a change. Returns {"checked", "changed"} or {"skipped": why}."""
    _ensure(con)
    marker = Path(case_dir) / "datastore" / "cache" / "us-irs-auto-revocation" / "last-check.txt"
    today = store.today()
    if not force and marker.exists() and marker.read_text().strip() == today:
        return {"skipped": "already looked at the IRS list today"}
    ids = [r[0] for r in con.execute("SELECT entity_id FROM business_workflow")]
    if not ids:
        return {"skipped": "no business has been checked yet"}
    m = _load("irs-auto-revocation")
    try:
        (download or m.download)(str(marker.parent))                  # a conditional request: a quick "not modified" unless the IRS published a newer list
    except (SystemExit, OSError) as e:
        return {"skipped": f"the IRS list could not be reached ({str(e)[:80]})"}
    marker.parent.mkdir(parents=True, exist_ok=True); marker.write_text(today)
    et = _etag(case_dir)
    if not force and et and not con.execute("SELECT 1 FROM business_workflow WHERE etag!=? LIMIT 1", (et,)).fetchone():
        return {"skipped": "the IRS list has not changed since every business was last checked"}
    res = _run_many(con, case_dir, ids, download=download, api=api, names=False)
    return {"checked": len(res), "changed": sum(1 for r in res.values() if r["changed"])}

def state(con, entity_id):
    """What the last check of a Business saw, for its page: {status, label, checked, revoked, reinstated, ev_id, action_id} or None. Reads only (a read-only connection works)."""
    r = con.execute("SELECT status, checked, revoked, reinstated, ev_id, action_id FROM business_workflow WHERE entity_id=?", (entity_id,)).fetchone()
    return None if r is None else {"status": r[0], "label": LABELS.get(r[0], r[0]), "checked": r[1], "revoked": r[2], "reinstated": r[3], "ev_id": r[4], "action_id": r[5]}

def auto(con, case_dir, limit=AUTO_LIMIT, download=None, api=None):
    """Check Businesses not yet checked (at most `limit` per call, so a big load never stalls a refresh), then look for changes in those already checked (recheck).
    Quiet unless a list matches or something changed. Returns {"ran", "matched", "waiting", "recheck"} (plus "problem" when no list could be read: tried again at the next refresh)."""
    if download is None and ("unittest" in sys.modules or os.environ.get("PRT_OFFLINE")):
        return {"off": True}                                          # a test run (or an offline install) never reaches the IRS unless a test supplies its own download
    _ensure(con)
    from . import intake
    held = intake.proposed(con)                                       # a record a source added on its own waits until a person keeps it
    todo = [r[0] for r in con.execute("SELECT id FROM entities WHERE type='Business' AND id NOT IN (SELECT entity_id FROM business_workflow) ORDER BY name") if r[0] not in held]
    out = {"ran": 0, "matched": 0, "waiting": len(todo)}
    if todo:
        batch = todo[:limit]
        try:
            res = _run_many(con, case_dir, batch, download=download, api=api)
            out.update(ran=len(res), matched=sum(1 for r in res.values() if r["status"] != "none"), waiting=len(todo) - len(batch))
        except Exception as e:
            out["problem"] = str(e)[:200]
            return out
    if not todo or len(todo) <= limit:
        try:
            out["recheck"] = recheck(con, case_dir, download, api)
        except Exception as e:
            out["recheck"] = {"problem": str(e)[:200]}
    return out
