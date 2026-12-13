"""Tax-exempt status workflow for a new Business: is it a listed nonprofit, and has its exemption been revoked? Standard library only.

    business added (or "Check tax-exempt status" on its page)
      1. IRS Automatic Revocation of Exemption list   by the business's EIN when the case holds one, else by its name (corporate endings such as Inc, LLC, Corp and
                                   punctuation are ignored; the name must otherwise be the same). The list (about 48 MB, every revocation since 2010) is kept in the case and the IRS is
                                   asked only whether it changed (ETag), as the us-irs-auto-revocation connector does.
      2. CharityAPI.org            when its key is set (Settings, API tokens): the same name (or the EIN) among the nonprofits the IRS lists as currently exempt.
      3. propose, for review       a match is saved as an evidence item and ONE Triage task (BIZ-n) holds the findings as changes to accept or dismiss: the EIN and dates as
                                   facts and, for a revocation, a finding in the register. Nothing is added to the case until a person accepts it.

Run automatically it is quiet unless a source matches: no match writes only a row in business_workflow, so it is not repeated. A match by name is a lead (a different
organization can share a name); the proposals say so. A revocation that is later reinstated is caught by the us-irs-auto-revocation watch (by EIN), not here."""
import importlib.util, json, os, re, sys, urllib.parse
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

def _info(con, eid):
    """(EIN digits or '', two-letter state or '') the case holds for a business."""
    ein = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='ein' LIMIT 1", (eid,)).fetchone()
    addr = " ".join(r[0] for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field IN ('address','standard_address','address_on_filing')", (eid,)))
    st = re.findall(r",\s*([A-Z]{2})\b\s*\d{5}", addr) or re.findall(r"\b([A-Z]{2})\s+\d{5}", addr)
    return (re.sub(r"\D", "", ein[0]) if ein else ""), (st[-1] if st else "")

def revocations(case_dir, targets, download=None):
    """({business id: (latest matching list row, matched by EIN)}, list date, note) for targets [(id, name, ein, state)]. One pass over the list rows."""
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
    out = {}
    for r in m.rows_of(raw):
        e = m.digits(r["tin"])
        hit = [by_ein[e]] if e in by_ein else []
        if not hit:
            for c in {core(r["name"]), core(r["sort_name"])} - {""}:
                for eid, st in by_core.get(c, []):
                    if not st or not r["state"] or st == r["state"].upper():
                        hit.append(eid)
        for eid in hit:
            n = m.normalize(r)
            if eid not in out or n["irs_revocation_date"] > out[eid][0]["irs_revocation_date"]:
                out[eid] = (n, e in by_ein)
    return out, modified, note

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

def _task(con, eid, name, ev_id, revoked):
    n = con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='business-workflow'").fetchone()[0] + 1
    aid = store.new_id()
    con.execute("INSERT INTO actions(id,ref,kind,title,subject_entity_id,sent_date,status,status_text,status_basis,next_step,source_evidence,updated,loaded_from,ai_class,ai_class_basis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, f"BIZ-{n}", "follow_up", (f"Tax exemption revoked: {name}" if revoked else f"Review tax-exempt listing for {name}")[:300], eid, store.today(), "new", "Business workflow", "manual",
                 "Accept or dismiss the proposed facts" + (" and the finding" if revoked else "") + "; check the match is the same organization", ev_id, store.today(), "business-workflow", "human", "manual"))
    return aid

def run(con, case_dir, entity_id, actor="", manual=False, download=None, api=None):
    """Check one Business. Returns {status, ev_id, action_id, proposed}. `download` replaces the IRS download and `api` the CharityAPI client (tests)."""
    return _run_many(con, case_dir, [entity_id], actor, manual, download, api)[entity_id]

def _run_many(con, case_dir, ids, actor="", manual=False, download=None, api=None):
    _ensure(con)
    targets = []
    for eid in ids:
        r = con.execute("SELECT name, type FROM entities WHERE id=?", (eid,)).fetchone()
        if r is None or r[1] != "Business":
            raise ValueError("the tax-exempt workflow runs on a Business record")
        ein, st = _info(con, eid)
        targets.append((eid, r[0], ein, st))
    rev, modified, note = revocations(case_dir, targets, download)
    ch, ch_note = charity(case_dir, targets, api)
    out = {}
    for eid, name, ein, st in targets:
        lines, props, revoked = [], [], False
        n, by_ein = rev.get(eid, (None, False))
        how = "matched by EIN" if by_ein else "matched by name"
        if n:
            revoked = not n["irs_reinstatement_date"]
            lines.append(f"IRS Automatic Revocation of Exemption list ({how}): {n['name']} (EIN {n['ein'][:2]}-{n['ein'][2:]}) exemption revoked effective {n['irs_revocation_date']}, "
                         f"posted {n['irs_revocation_posted'] or 'date not given'}" + (f", reinstated {n['irs_reinstatement_date']}." if n["irs_reinstatement_date"] else ", not reinstated on the list."))
        c = ch.get(eid)
        if c:
            lines.append(f"CharityAPI.org ({'matched by EIN' if ein else 'matched by name'}): {c['name']} (EIN {c['ein'][:2]}-{c['ein'][2:]}) is listed as a current tax-exempt organization, "
                         f"NTEE {c['ntee_code'] or 'none'}, ruling {c['irs_ruling_year'] or 'none'}.")
        if not lines:
            con.execute("INSERT OR REPLACE INTO business_workflow(entity_id,status,checked,note) VALUES (?,?,?,?)", (eid, "none", store.today(), ch_note[:300]))
            out[eid] = {"status": "none", "ev_id": "", "action_id": "", "proposed": 0}
            continue
        ev_id = _save_evidence(con, case_dir, name, lines + [f"Revocation list file: {note}."])
        aid = _task(con, eid, name, ev_id, revoked)
        src = n or c
        wanted = [("ein", src["ein"], lines[0]), ("irs_subsection", src.get("subsection") or src.get("irs_subsection") or "", lines[0])]
        if n:
            wanted += [("irs_revocation_date", n["irs_revocation_date"], lines[0]), ("irs_revocation_posted", n["irs_revocation_posted"], lines[0]),
                       ("irs_reinstatement_date", n["irs_reinstatement_date"], lines[0])]
        if c:
            wanted += [("ntee_code", c["ntee_code"], lines[-1]), ("irs_ruling_year", c["irs_ruling_year"], lines[-1])]
        for field, value, q in wanted:
            if value and not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field=? AND value=?", (eid, field, value)).fetchone():
                props.append(("fact", {"entity": eid, "field": field, "value": value, "date": "", "entity_name": name}, f"Add to {name}: {field} = {value}", q))
        if revoked:
            payload = {"entity": eid, "category": "tax-exempt-status", "entity_name": name,
                       "issue": f"IRS automatically revoked this organization's tax exemption effective {n['irs_revocation_date']} (no return or notice filed three years in a row); no reinstatement on the list",
                       "detail": f"Posted to the IRS revocation list {n['irs_revocation_posted'] or 'date not given'}. The match was {how}; confirm it is the same organization. "
                                 "Revoked organizations are not eligible to receive tax-deductible contributions unless reinstated."}
            props.append(("finding", payload, f"Finding (tax-exempt-status) on {name}: exemption revoked {n['irs_revocation_date']}", lines[0]))
        got = 0
        for kind, payload, summary, quote in props:
            if enrich.twin(con, kind, payload) or con.execute("SELECT 1 FROM ai_enrichments WHERE action_id=? AND kind=? AND payload=?", (aid, kind, json.dumps(payload))).fetchone():
                continue
            con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,reason,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (store.new_id(), aid, kind, json.dumps(payload), summary[:300], "high" if (by_ein or ein) else "medium", ev_id, quote[:600], "proposed",
                         WHY if kind == "fact" else "findings are always approved by a person", store.today()))
            got += 1
        triage.log(con, aid, f"Tax-exempt workflow {'run by ' + actor if manual and actor else 'ran'}: {got} change(s) proposed from {ev_id}", actor or "workflow")
        con.execute("INSERT OR REPLACE INTO business_workflow(entity_id,status,checked,ev_id,action_id,note) VALUES (?,?,?,?,?,?)", (eid, "revoked" if revoked else "listed", store.today(), ev_id, aid, ""))
        out[eid] = {"status": "revoked" if revoked else "listed", "ev_id": ev_id, "action_id": aid, "proposed": got}
    return out

def auto(con, case_dir, limit=AUTO_LIMIT, download=None, api=None):
    """Check Businesses not yet checked (at most `limit` per call, so a big load never stalls a refresh). Quiet unless a list matches.
    Returns {"ran", "matched", "waiting"} (plus "problem" when no list could be read: it is tried again at the next refresh)."""
    if download is None and ("unittest" in sys.modules or os.environ.get("PRT_OFFLINE")):
        return {"off": True}                                          # a test run (or an offline install) never reaches the IRS unless a test supplies its own download
    _ensure(con)
    todo = [r[0] for r in con.execute("SELECT id FROM entities WHERE type='Business' AND id NOT IN (SELECT entity_id FROM business_workflow) ORDER BY name")]
    if not todo:
        return {"ran": 0, "matched": 0, "waiting": 0}
    batch = todo[:limit]
    try:
        res = _run_many(con, case_dir, batch, download=download, api=api)
    except Exception as e:
        return {"ran": 0, "matched": 0, "waiting": len(todo), "problem": str(e)[:200]}
    return {"ran": len(res), "matched": sum(1 for r in res.values() if r["status"] != "none"), "waiting": len(todo) - len(batch)}
