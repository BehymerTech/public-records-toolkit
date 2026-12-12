"""Address enrichment workflow: what the county says about an address, and who in the case that connects to. Standard library only.

    address added (or "Run address workflow" on the address page)
      1. confirm the county       a county fact on the address (the Census geocoder connector records one; it is free, needs no key, and returns the county, FIPS-style
                                   tract and coordinates. It is run here when the address has none)
      2. find the county source   config/county-sources.yaml names, per county, where its parcel list is (a CSV or a zip of one). No source for the county: the run
                                   stops and says so, with what to add
      3. search the address       the parcel(s) at that address: parcel id, owner(s), mailing address, last sale, assessed value
      4. look for connections     each owner is compared with the Persons and Businesses already in the case (county order LAST FIRST is handled, "AND" splits co-owners,
                                   Ltd/LLC differences are ignored), and the owner's mailing address with the Addresses already in the case
      5. propose, for review      the lookup is saved as an evidence item (hashed, with the county file it came from). If there is a connection, or a person ran the
                                   workflow, ONE Triage task is created holding the findings as changes to accept or dismiss: the owner facts on the address and a link
                                   from each matched owner to it. Nothing is added to the case until a person accepts it.

Run automatically on a new address it is quiet unless it finds a connection to the case: no task, no facts, only a row in address_workflow so it is not repeated.
Run by hand it always leaves the result on the address page and in Triage. A parcel owner matching a name is a lead (the owner of record is not necessarily the person
who lives there), and the proposals say so."""
import json, re
from pathlib import Path
from . import addresses, entity_match, parcels, store, triage

ORG = re.compile(r"\b(llc|inc|ltd|corp|co|company|trust|trustee|estate|church|ministries|foundation|association|properties|holdings|partners|lp|llp|bank|mortgage|homes|realty|investments?|group|club|school|schools|board|city|county|authority|ohio|state)\b", re.I)
AUTO_LIMIT = 3                                                    # new addresses worked per refresh, so a big load never stalls the run behind network calls

def _state_of(con, eid):
    r = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='standard_address' LIMIT 1", (eid,)).fetchone()
    m = re.search(r",\s*([A-Z]{2})\s+\d{5}", r[0] if r else "")
    return m.group(1) if m else ""

def _county(con, eid):
    r = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='county' ORDER BY rowid LIMIT 1", (eid,)).fetchone()
    return r[0] if r else ""

def owner_names(owner):
    """The people or businesses a county owner line names, in 'First Last' order: 'PEMBERLY DAVID A AND / CHERYL R' -> ['David Pemberly', 'Cheryl Pemberly']."""
    out, last = [], ""
    for part in re.split(r"\s+AND\s+|\s*/\s*|\s*&\s*|;", str(owner or "").strip()):
        part = re.sub(r"\s+", " ", part.strip(" ,"))
        if not part:
            continue
        if ORG.search(part):
            out.append(part.title()); continue
        w = [x for x in part.split() if not re.fullmatch(r"[A-Z]\.?", x) and x.upper() not in ("JR", "SR", "II", "III", "ETAL", "ET", "AL", "TR", "TRUSTEE", "LE", "LIFE")]
        if not w:
            continue
        if not last or len(w) >= 2 and out == []:
            last, first = w[0], " ".join(w[1:])
        else:                                                     # a co-owner written with a first name only shares the first owner's surname
            first = " ".join(w) if len(w) == 1 or w[0].upper() != last.upper() else " ".join(w[1:])
        out.append(f"{first} {last}".title().strip())
    return out

def _connections(con, parcel, self_id):
    """[{name, owner_line, matches: [entity candidates]}] for owners that match case records, and mailing-address matches."""
    found = []
    for nm in owner_names(parcel["owner"]):
        hits = [h for h in entity_match.find(con, nm, types=("Person", "Business"), limit=3, exclude=(self_id,)) if h["score"] >= 0.8]
        if hits:
            found.append({"kind": "owner", "name": nm, "hits": hits})
    mail = ", ".join(x for x in (parcel["mail1"], parcel["mail2"], parcel["mail3"]) if x)
    mk = addresses.normalize(mail)
    if mk["street"] and mk["street"] != addresses.normalize(parcel["location"])["street"]:
        for eid, name in con.execute("SELECT id, name FROM entities WHERE type='Address' AND id!=?", (self_id,)):
            if addresses.compatible(addresses.normalize(name), mk):
                found.append({"kind": "mailing", "name": name, "hits": [{"id": eid, "type": "Address", "name": name, "score": 1.0}], "mail": mail})
    return found

def _save_evidence(con, case_dir, address, parcels_found, spec, src_name):
    """The county's answer as an evidence item (a text original: what was searched, in which county file, and each parcel line), the normal way."""
    from runner import run as runner
    from . import ingest
    lines = [f"County parcel lookup for {address}", f"County source: {spec.get('county', '')} County, {spec.get('state', '')} ({src_name}; index built {spec.get('_built', '')})", ""]
    lines += ["Parcel " + p["parcel_id"] + " at " + p["location"] + (", " + p["city"] if p.get("city") else "") + " " + p["zip"] + ": owner " + (p["owner"] or "not given")
              + (", mailing address " + ", ".join(x for x in (p["mail1"], p["mail2"], p["mail3"]) if x) if p["mail1"] or p["mail3"] else "")
              + (f"; last sale {p['sale_date']}" if p["sale_date"] else "") + (f" for ${p['sale_price']:,.0f}" if p["sale_price"] else "") + (f"; assessed ${p['assessed']:,.0f}" if p["assessed"] else "") + "." for p in parcels_found]
    title = f"County parcel lookup: {address}"
    text = "\n".join(lines) + "\n"
    doc = {"evidence": {"title": title, "type": "records-api", "tier": "T1", "source_location": str(spec.get("file", "")), "originals": [{"filename": "lookup.txt", "text": text}], "text": [{"filename": "lookup.txt", "text": text}],
                        "content_md": f"# {title}\n\n" + "\n".join("- " + l for l in lines[3:])}}
    ev_id, folder, meta = runner.write_evidence(case_dir, {"tier": "T1", "id": "workflow-address-enrichment"}, doc, {"address": address})
    ingest.record_evidence(con, case_dir, ev_id, folder, meta, doc["evidence"]["content_md"], doc["evidence"]["text"], ["lookup.txt"], connector="workflow-address-enrichment", inputs={"address": address})
    return ev_id, text

def run(con, case_dir, entity_id, actor="", manual=False, geocode=None):
    """Run the workflow on one Address. Returns {status, steps, county, ev_id, action_id, proposed}. `geocode(address)` may be given to replace the Census call (tests)."""
    from . import enrich
    row = con.execute("SELECT name, type FROM entities WHERE id=?", (entity_id,)).fetchone()
    if row is None or row[1] != "Address":
        raise ValueError("the address workflow runs on an Address record")
    name = row[0]
    steps, rep = [], {"status": "", "county": "", "ev_id": "", "action_id": "", "proposed": 0}
    def step(s, ok, detail):
        steps.append({"step": s, "ok": ok, "detail": detail})
    def finish(status):
        rep.update(status=status, steps=steps)
        con.execute("INSERT OR REPLACE INTO address_workflow(entity_id,status,county,source_id,steps,ev_id,action_id,manual,ran) VALUES (?,?,?,?,?,?,?,?,?)",
                    (entity_id, status, rep["county"], rep.get("source_id", ""), json.dumps(steps), rep["ev_id"], rep["action_id"], 1 if manual else 0, store.today()))
        return rep
    n = addresses.normalize(name)
    if not n["street"] or n["street"].startswith("PO BOX"):
        step("street address", False, "a PO box or an address with no house number has no parcel")
        return finish("no-parcel")
    county = _county(con, entity_id)
    if not county:
        try:
            (geocode or _geocode)(con, entity_id, name)
            county = _county(con, entity_id)
        except Exception as e:
            step("confirm county", False, f"the Census geocoder could not be reached or did not answer ({str(e)[:120]}); run it again later or add a county fact by hand")
            return finish("no-county")
    if not county:
        step("confirm county", False, "the Census geocoder did not match this address, so its county is unknown: add a county fact by hand (Add a fact: county) and run the workflow again")
        return finish("no-county")
    rep["county"] = county
    step("confirm county", True, f"{county} (Census geocoder)")
    spec = parcels.source_for(case_dir, county, _state_of(con, entity_id))
    if spec is None:
        step("find county source", False, f"no source is set up for {county}. Add one to config/county-sources.yaml (a CSV or zip of the county's parcel list, with the column headings)")
        return finish("no-source")
    rep["source_id"] = spec["id"]
    pcon = parcels.open_index(case_dir, spec["id"])
    if pcon is None:
        step("find county source", False, f"source {spec['id']} is set up but its index is not built: run  python3 tools/county_parcels.py CASE build --source-id {spec['id']}")
        return finish("no-source")
    try:
        meta = parcels.info(pcon)
        spec = dict(spec, _built=meta.get("built", "")[:10])
        found = parcels.lookup_address(pcon, name, limit=5)
    finally:
        pcon.close()
    step("find county source", True, f"{spec['id']} ({Path(meta.get('source', '')).name})")
    if not found:
        step("search the address", False, "no parcel at this address in the county list")
        return finish("no-match")
    step("search the address", True, "; ".join(f"{p['parcel_id']}: {p['owner'] or 'no owner given'}" for p in found))
    conns = [c for p in found for c in _connections(con, p, entity_id)]
    step("look for connections", bool(conns), ("; ".join(f"{c['name']} -> " + ", ".join(h["name"] for h in c["hits"]) for c in conns)) if conns else "no owner or mailing address matches a record already in the case")
    if not conns and not manual:
        return finish("no-connection")
    ev_id, text = _save_evidence(con, case_dir, name, found, spec, Path(meta.get("source", "")).name)
    rep["ev_id"] = ev_id
    line = {p["parcel_id"]: next((l for l in text.splitlines() if l.startswith("Parcel " + p["parcel_id"])), "") for p in found}
    old = con.execute("SELECT action_id FROM address_workflow WHERE entity_id=?", (entity_id,)).fetchone()
    aid = _task(con, entity_id, name, ev_id, conns, old[0] if old else "")
    rep["action_id"] = aid
    props = []
    for p in found:
        q = line[p["parcel_id"]]
        for field, value in (("parcel_id", p["parcel_id"]), ("parcel_owner", p["owner"]), ("parcel_mailing_address", ", ".join(x for x in (p["mail1"], p["mail2"], p["mail3"]) if x)),
                             ("parcel_last_sale", (f"${p['sale_price']:,.0f}" if p["sale_price"] else "") + (f" on {p['sale_date']}" if p["sale_date"] else "")), ("parcel_assessed", f"${p['assessed']:,.0f}" if p["assessed"] else "")):
            value = value.strip()
            if value and not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field=? AND lower(value)=lower(?)", (entity_id, field, value)).fetchone():
                props.append(("fact", {"entity": entity_id, "field": field, "value": value, "date": "", "entity_name": name}, f"Add to {name}: {field} = {value}", q))
    for c in conns:
        for h in c["hits"][:1]:
            if c["kind"] == "owner":
                a, b, kind = h["id"], entity_id, "owner of the property at"
                q = next((line[p["parcel_id"]] for p in found if c["name"].split()[-1].lower() in p["owner"].lower()), "")
            else:
                a, b, kind = entity_id, h["id"], "same owner mailing address as"
                q = line[found[0]["parcel_id"]]
            if q and not enrich._link_exists(con, a, b, kind):
                props.append(("link", {"a": a, "b": b, "kind": kind, "a_name": store_name(con, a), "b_name": store_name(con, b)},
                              f"Link {store_name(con, a)} and {store_name(con, b)}: {kind}", q))
    for kind, payload, summary, quote in props:
        if not con.execute("SELECT 1 FROM ai_enrichments WHERE action_id=? AND kind=? AND payload=? AND status IN ('proposed','applied')", (aid, kind, json.dumps(payload))).fetchone():
            con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,reason,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (store.new_id(), aid, kind, json.dumps(payload), summary[:300], "high", ev_id, quote[:600], "proposed",
                         "from the county parcel list; the owner of record is not necessarily who lives there", store.today()))
            rep["proposed"] += 1
    step("propose for review", True, f"{rep['proposed']} change(s) waiting in Triage" if rep["proposed"] else "everything the county says is already recorded")
    triage.log(con, aid, f"Address workflow {'run by ' + actor if manual and actor else 'ran'}: {rep['proposed']} change(s) proposed from {ev_id}", actor or "workflow")
    waiting = con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE action_id=? AND status='proposed'", (aid,)).fetchone()[0]
    return finish("proposed" if waiting else "no-connection")

def store_name(con, eid):
    r = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()
    return r[0] if r else ""

def _task(con, entity_id, name, ev_id, conns, existing_id=""):
    """The one Triage task for this address (reused on a re-run, reopened when it was complete)."""
    if existing_id and con.execute("SELECT 1 FROM actions WHERE id=?", (existing_id,)).fetchone():
        con.execute("UPDATE actions SET status=CASE WHEN status='complete' THEN 'new' ELSE status END, source_evidence=CASE WHEN instr(source_evidence,?)>0 THEN source_evidence ELSE trim(source_evidence||'; '||?,'; ') END, updated=? WHERE id=?", (ev_id, ev_id, store.today(), existing_id))
        return existing_id
    why = ("; ".join(f"{c['name']} matches {c['hits'][0]['name']}" for c in conns)) if conns else "run by a person"
    aid = store.new_id()
    n = con.execute("SELECT COUNT(*) FROM actions WHERE loaded_from='address-workflow'").fetchone()[0] + 1
    con.execute("INSERT INTO actions(id,ref,kind,title,subject_entity_id,sent_date,status,status_text,status_basis,next_step,source_evidence,updated,loaded_from,ai_class,ai_class_basis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, f"ADDR-{n}", "follow_up", f"Review county owner records for {name}"[:300], entity_id, store.today(), "new", "Address workflow", "manual",
                 f"Accept or dismiss the proposed owner facts and links ({why})"[:500], ev_id, store.today(), "address-workflow", "human", "manual"))
    return aid

def _geocode(con, entity_id, name):
    """Ask the Census geocoder (the same service and parser as the census-geocoder connector, called here directly so it can run inside another run) and record the
    county, standard address, tract and coordinates it returns on the address, T1, with the service as the source."""
    import importlib.util
    f = Path(__file__).resolve().parents[1] / "connectors" / "us" / "census-geocoder" / "fetch.py"
    sp = importlib.util.spec_from_file_location("census_geocoder_fetch", f); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    hit = m.parse(m.lookup(name))
    if not hit:
        return
    note = "US Census geocoder match (address workflow); the Bureau's address ranges agree with the text, which does not place anyone there"
    for field, val in (("standard_address", hit["matched"]), ("county", hit["county"]), ("census_tract", hit["tract"]), ("coordinates", f"{hit['lat']}, {hit['lon']}" if hit.get("lat") is not None else "")):
        if val:
            store.add_fact(con, entity_id, field, val, note=note, tier="T1", url=m.URL.split("?")[0], loaded_from="address-workflow:census-geocoder")

def auto(con, case_dir, limit=AUTO_LIMIT):
    """Start the workflow on Addresses it has not run on (at most `limit`, so one refresh never waits long on the network). Quiet: it creates a Triage task only when an
    owner or mailing address connects to the case. Returns {"ran", "proposed", "waiting"}. Addresses without a source or county are retried only by a person."""
    if not parcels.load_sources(case_dir):
        return {}
    todo = [r[0] for r in con.execute("SELECT id FROM entities WHERE type='Address' AND id NOT IN (SELECT entity_id FROM address_workflow) ORDER BY name")]
    out = {"ran": 0, "proposed": 0, "waiting": max(0, len(todo) - limit)}
    for eid in todo[:limit]:
        try:
            r = run(con, case_dir, eid)
            out["ran"] += 1; out["proposed"] += 1 if r["status"] == "proposed" else 0
        except Exception as e:
            con.execute("INSERT OR REPLACE INTO address_workflow(entity_id,status,steps,ran) VALUES (?,?,?,?)", (eid, "error", json.dumps([{"step": "error", "ok": False, "detail": str(e)[:200]}]), store.today()))
    return out

def state(con, entity_id):
    """The last run on an address, for the page: {status, county, steps, ev_id, action_id, manual, ran} or None."""
    r = con.execute("SELECT status, county, source_id, steps, ev_id, action_id, manual, ran FROM address_workflow WHERE entity_id=?", (entity_id,)).fetchone()
    if r is None:
        return None
    return {"status": r[0], "county": r[1], "source_id": r[2], "steps": json.loads(r[3] or "[]"), "ev_id": r[4], "action_id": r[5], "manual": bool(r[6]), "ran": r[7]}
