"""Address enrichment workflow: what the county says about an address, and who in the case that connects to. Standard library only.

    address added (or "Run address workflow" on the address page)
      1. confirm the county       a county fact on the address (the Census geocoder connector records one; it is free, needs no key, and returns the county, FIPS-style
                                   tract and coordinates. It is run here when the address has none)
      2. find the county source   config/county-sources.yaml names, per county, where its parcel list is: a CSV or a zip of one (indexed once), or a live ArcGIS layer
                                   or JSON web service. No source for the county: the run stops and says so, with what to add
      3. search the address       the parcel(s) at that address: parcel id, owner(s), mailing address, last sale, assessed value
      4. look for connections     each owner is compared with the Persons and Businesses already in the case (county order LAST FIRST is handled, "AND" splits co-owners,
                                   Ltd/LLC differences are ignored), and the owner's mailing address with the Addresses already in the case
      4b. other lists            config/address-lookups.yaml may name other lists searched by address (tax-exempt organizations, say): who is registered there
      5. propose, for review      the lookup is saved as an evidence item (hashed, with the county file it came from). If there is a connection, or a person ran the
                                   workflow, ONE Triage task is created holding the findings as changes to accept or dismiss: the owner facts on the address and a link
                                   from each matched owner to it. Nothing is added to the case until a person accepts it.

Run automatically on a new address it is quiet unless it finds a connection to the case: no task, no facts, only a row in address_workflow so it is not repeated.
Run by hand it always leaves the result on the address page and in Triage. A parcel owner matching a name is a lead (the owner of record is not necessarily the person
who lives there), and the proposals say so."""
import json, re
from pathlib import Path
from . import addrtables, addresses, entity_match, parcels, store, triage

ORG = re.compile(r"\b(llc|inc|ltd|corp|co|company|trust|trustee|estate|church|ministries|foundation|association|properties|holdings|partners|lp|llp|bank|mortgage|homes|realty|investments?|group|club|school|schools|board|city|county|authority|ohio|state)\b", re.I)
SETTINGS = ("config", "state", "address-workflow.json")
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

def settings(case_dir):
    """{"automatic": bool}: whether new addresses start the workflow by themselves (default yes). Kept in config/state/address-workflow.json."""
    p = Path(case_dir).joinpath(*SETTINGS)
    try:
        return {"automatic": bool(json.loads(p.read_text()).get("automatic", True))}
    except (OSError, ValueError, AttributeError):
        return {"automatic": True}

def set_automatic(case_dir, on):
    p = Path(case_dir).joinpath(*SETTINGS); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"automatic": bool(on)}))
    return settings(case_dir)

def _ensure(con):
    cols = {r[1] for r in con.execute("PRAGMA table_info(address_workflow)")}
    for c in ("owners", "built"):
        if c not in cols:
            con.execute(f"ALTER TABLE address_workflow ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")

def set_county(con, entity_id, county, actor=""):
    """A person's answer when the geocoder could not place the address: recorded as a county fact (note says who), and the workflow can be run again."""
    from . import edit
    county = store.norm(county)
    if not county or len(county) > 80:
        raise ValueError("give the county's name, for example Montgomery County")
    if not re.search(r"(?i)county|parish|borough", county):
        county += " County"
    edit.add_fact(con, entity_id, "county", county, note=f"set by {actor or 'a person'} (address workflow)")
    return county

def _owner_lines(found):
    return sorted({p["owner"] for p in found if p.get("owner")})

def _parcel_line(p):
    return ("Parcel " + p["parcel_id"] + " at " + p["location"] + (", " + p["city"] if p.get("city") else "") + " " + p["zip"] + ": owner " + (p["owner"] or "not given")
            + (", mailing address " + ", ".join(x for x in (p["mail1"], p["mail2"], p["mail3"]) if x) if p["mail1"] or p["mail3"] else "")
            + (f"; last sale {p['sale_date']}" if p["sale_date"] else "") + (f" for ${p['sale_price']:,.0f}" if p["sale_price"] else "") + (f"; assessed ${p['assessed']:,.0f}" if p["assessed"] else "") + ".")

def _save_evidence(con, case_dir, address, lines, source_label, location):
    """The county's answer as an evidence item (a text original: what was searched, where, and each line found), the normal way."""
    from runner import run as runner
    from . import ingest
    text = "\n".join([f"County parcel lookup for {address}", f"Searched: {source_label}", ""] + lines) + "\n"
    title = f"County parcel lookup: {address}"
    same = con.execute("SELECT e.ev_id FROM evidence e JOIN evidence_files f ON f.ev_id=e.ev_id AND f.role='text' WHERE e.title=? AND substr(f.text_md, instr(f.text_md, char(10)) + 1)=? ORDER BY e.ev_id LIMIT 1",
                       (title, text.split("\n", 1)[1])).fetchone()
    if same:                                                                # the same answer as an earlier run (the first line, with the title, aside): no second evidence item
        return same[0], text
    doc = {"evidence": {"title": title, "type": "records-api", "tier": "T1", "source_location": location, "originals": [{"filename": "lookup.txt", "text": text}], "text": [{"filename": "lookup.txt", "text": text}],
                        "content_md": f"# {title}\n\n" + "\n".join("- " + l for l in [f"Searched: {source_label}"] + lines)}}
    ev_id, folder, meta = runner.write_evidence(case_dir, {"tier": "T1", "id": "workflow-address-enrichment"}, doc, {"address": address})
    ingest.record_evidence(con, case_dir, ev_id, folder, meta, doc["evidence"]["content_md"], doc["evidence"]["text"], ["lookup.txt"], connector="workflow-address-enrichment", inputs={"address": address})
    return ev_id, text

def _other_hits(con, case_dir, name, entity_id, county=""):
    """[{label, link_kind, lines, conns}] from every list in address-lookups.yaml that has an index: the rows at this address and which names are already in the case."""
    out = []
    cw = parcels._words(re.sub(r"(?i)\bcounty\b", "", county))
    for sp in addrtables.load(case_dir):
        if sp.get("county") and parcels._words(re.sub(r"(?i)\bcounty\b", "", str(sp["county"]))) != cw:
            continue                                            # a list that covers one county is not searched for an address in another
        rows = addrtables.hits(case_dir, sp, name)
        if not rows:
            continue
        last_first = sp.get("name_order") == "last_first"
        lines, conns = [], []
        for r in rows:
            extra = "; ".join(f"{k} {v}" for k, v in r["shown"].items())
            line = f"{sp.get('label', sp['id'])}: {r['name']} at {name}" + (f" ({extra})" if extra else "") + "."
            matched = False
            for nm in (owner_names(r["name"]) if last_first else [r["name"]]):
                hs = [h for h in entity_match.find(con, nm, types=("Person", "Business"), limit=1, exclude=(entity_id,)) if h["score"] >= 0.8]
                if hs:
                    conns.append({"kind": "other", "name": nm, "hits": hs, "line": line, "link_kind": sp.get("link_kind") or "listed at"}); matched = True
            if matched or sp.get("list_all", True):
                lines.append(line)                      # a list of private people (a voter file) only names the ones the case already holds
        out.append({"label": sp.get("label", sp["id"]), "lines": lines, "conns": conns, "count": len(rows)})
    return out

def run(con, case_dir, entity_id, actor="", manual=False, geocode=None, fetch=None):
    """Run the workflow on one Address. Returns {status, steps, county, ev_id, action_id, proposed}. `geocode(con, id, name)` may replace the Census call and `fetch` the
    live-source network call (tests)."""
    from . import enrich
    _ensure(con)
    row = con.execute("SELECT name, type FROM entities WHERE id=?", (entity_id,)).fetchone()
    if row is None or row[1] != "Address":
        raise ValueError("the address workflow runs on an Address record")
    name = row[0]
    prev = con.execute("SELECT action_id, owners FROM address_workflow WHERE entity_id=?", (entity_id,)).fetchone()
    steps, rep, owners_now, built = [], {"status": "", "county": "", "ev_id": "", "action_id": "", "proposed": 0}, [], ""
    def step(s, ok, detail):
        steps.append({"step": s, "ok": ok, "detail": detail})
    def finish(status):
        rep.update(status=status, steps=steps)
        con.execute("INSERT OR REPLACE INTO address_workflow(entity_id,status,county,source_id,steps,ev_id,action_id,manual,ran,owners,built) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (entity_id, status, rep["county"], rep.get("source_id", ""), json.dumps(steps), rep["ev_id"], rep["action_id"] or (prev[0] if prev else ""), 1 if manual else 0, store.today(),
                     json.dumps(owners_now), built))
        return rep
    n = addresses.normalize(name)
    if n["street"].startswith("PO BOX"):
        step("street address", True, "a PO box is a mailing address only: it is never looked up (a parcel owner's PO box is still compared with the case's mailing addresses)")
        if not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='address_use'", (entity_id,)).fetchone():
            store.add_fact(con, entity_id, "address_use", "mailing address only (PO box)", note="set by the address workflow: a PO box is not a place a person lives or a business operates", loaded_from="address-workflow")
        return finish("mailing-only")
    if not n["street"]:
        step("street address", False, "no house number and street: there is nothing to look up")
        return finish("no-parcel")
    county = _county(con, entity_id)
    if not county:
        try:
            (geocode or _geocode)(con, entity_id, name)
            county = _county(con, entity_id)
        except Exception as e:
            step("confirm county", False, f"the Census geocoder could not be reached or did not answer ({str(e)[:120]}); run it again later or set the county by hand")
            return finish("no-county")
    if not county:
        step("confirm county", False, "the Census geocoder did not match this address, so its county is unknown: set the county by hand below and run the workflow again")
        return finish("no-county")
    rep["county"] = county
    step("confirm county", True, f"{county}")
    spec = parcels.source_for(case_dir, county, _state_of(con, entity_id))
    if spec is None:
        step("find county source", False, f"no source is set up for {county}. Add one (python3 tools/county_parcels.py CASE library) or write it in config/county-sources.yaml: a CSV or zip of the county's parcel list, or a live ArcGIS layer or JSON service")
        return finish("no-source")
    rep["source_id"] = spec["id"]
    try:
        found, meta = parcels.search(case_dir, spec, name, fetch=fetch)
    except FileNotFoundError:
        step("find county source", False, f"source {spec['id']} is set up but its index is not built: run  python3 tools/county_parcels.py CASE build --source-id {spec['id']}")
        return finish("no-source")
    except ValueError as e:
        step("find county source", False, str(e)[:300])
        return finish("error")
    built = meta["built"]
    label = f"{spec.get('county', '')} County, {spec.get('state', '')} parcel list {spec['id']} ({Path(meta['source']).name if spec.get('type', 'csv') == 'csv' else meta['source']}; {'index built' if spec.get('type', 'csv') == 'csv' else 'searched live'} {built})"
    step("find county source", True, f"{spec['id']} ({spec.get('type', 'csv')})")
    others = _other_hits(con, case_dir, name, entity_id, county)
    if not found and not others:
        step("search the address", False, "no parcel at this address in the county list")
        return finish("no-match")
    owners_now = _owner_lines(found)
    step("search the address", True, ("; ".join(f"{p['parcel_id']}: {p['owner'] or 'no owner given'}" for p in found) if found else "no parcel") + "".join(f"; {o['label']}: {o['count']} found, {len(o['conns'])} in the case" for o in others))
    old = json.loads(prev[1]) if prev and prev[1] else []
    changed = bool(old and owners_now and set(old) != set(owners_now))
    conns = [c for p in found for c in _connections(con, p, entity_id)] + [c for o in others for c in o["conns"]]
    step("look for connections", bool(conns), ("; ".join(f"{c['name']} -> " + ", ".join(h["name"] for h in c["hits"]) for c in conns)) if conns else "no owner, registrant or mailing address matches a record already in the case")
    if changed:
        step("changes since the last run", True, f"owner was {' / '.join(old)}; now {' / '.join(owners_now)}")
    if not conns and not manual and not changed:
        return finish("no-connection")
    plines = [_parcel_line(p) for p in found]
    ev_id, text = _save_evidence(con, case_dir, name, plines + [l for o in others for l in o["lines"]], label, spec.get("file") or spec.get("layer_url") or spec.get("url", ""))
    rep["ev_id"] = ev_id
    line = {p["parcel_id"]: _parcel_line(p) for p in found}
    aid = _task(con, entity_id, name, ev_id, conns, prev[0] if prev else "", changed)
    rep["action_id"] = aid
    props = []
    for p in found:
        q = line[p["parcel_id"]]
        for field, value in (("parcel_id", p["parcel_id"]), ("parcel_owner", p["owner"]), ("parcel_mailing_address", ", ".join(x for x in (p["mail1"], p["mail2"], p["mail3"]) if x)),
                             ("parcel_last_sale", (f"${p['sale_price']:,.0f}" if p["sale_price"] else "") + (f" on {p['sale_date']}" if p["sale_date"] else "")), ("parcel_assessed", f"${p['assessed']:,.0f}" if p["assessed"] else "")):
            value = value.strip()
            if value and not con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field=? AND lower(value)=lower(?)", (entity_id, field, value)).fetchone():
                props.append(("fact", {"entity": entity_id, "field": field, "value": value, "date": "", "entity_name": name}, f"Add to {name}: {field} = {value}", q))
        if changed and p["owner"]:
            v = f"was {' / '.join(old)}; county list of {built} shows {' / '.join(owners_now)}"
            props.append(("fact", {"entity": entity_id, "field": "county_owner_changed", "value": v, "date": "", "entity_name": name}, f"Add to {name}: county_owner_changed = {v}", q))
            break
    for c in conns:
        for h in c["hits"][:1]:
            if c["kind"] == "owner":
                a, b, kind = h["id"], entity_id, "owner of the property at"
                q = next((line[p["parcel_id"]] for p in found if c["name"].split()[-1].lower() in p["owner"].lower()), "")
            elif c["kind"] == "other":
                a, b, kind, q = h["id"], entity_id, c["link_kind"], c["line"]
            else:
                a, b, kind = entity_id, h["id"], "same owner mailing address as"
                q = line[found[0]["parcel_id"]] if found else ""
            if q and not enrich._link_exists(con, a, b, kind):
                props.append(("link", {"a": a, "b": b, "kind": kind, "a_name": store_name(con, a), "b_name": store_name(con, b)},
                              f"Link {store_name(con, a)} and {store_name(con, b)}: {kind}", q))
    for kind, payload, summary, quote in props:
        other = enrich.twin(con, kind, payload)
        if other:                                                           # already waiting (on this task or another address's, such as the same two addresses linked from both ends)
            enrich.also_found(con, other, ev_id, "address workflow")
        elif not con.execute("SELECT 1 FROM ai_enrichments WHERE action_id=? AND kind=? AND payload=? AND status IN ('proposed','applied')", (aid, kind, json.dumps(payload))).fetchone():
            con.execute("INSERT INTO ai_enrichments(id,action_id,kind,payload,summary,confidence,evidence,quote,status,reason,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (store.new_id(), aid, kind, json.dumps(payload), summary[:300], "high", ev_id, quote[:600], "proposed",
                         "from a public list; the name on a list is not necessarily who lives or works there", store.today()))
            rep["proposed"] += 1
    step("propose for review", True, f"{rep['proposed']} change(s) waiting in Triage" if rep["proposed"] else "everything found is already recorded")
    triage.log(con, aid, f"Address workflow {'run by ' + actor if manual and actor else 'ran'}: {rep['proposed']} change(s) proposed from {ev_id}", actor or "workflow")
    waiting = con.execute("SELECT COUNT(*) FROM ai_enrichments WHERE action_id=? AND status='proposed'", (aid,)).fetchone()[0]
    return finish("proposed" if waiting else "no-connection")

def store_name(con, eid):
    r = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone()
    return r[0] if r else ""

def _task(con, entity_id, name, ev_id, conns, existing_id="", changed=False):
    """The one Triage task for this address (reused on a re-run, reopened when it was complete)."""
    if existing_id and con.execute("SELECT 1 FROM actions WHERE id=?", (existing_id,)).fetchone():
        con.execute("UPDATE actions SET status=CASE WHEN status='complete' THEN 'new' ELSE status END, source_evidence=CASE WHEN instr(source_evidence,?)>0 THEN source_evidence ELSE trim(source_evidence||'; '||?,'; ') END, updated=? WHERE id=?", (ev_id, ev_id, store.today(), existing_id))
        return existing_id
    why = ("; ".join(f"{c['name']} matches {c['hits'][0]['name']}" for c in conns)) if conns else ("the county owner changed" if changed else "run by a person")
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
    """Start the workflow on Addresses it has not run on, and run it again where a county source changed since (a list rebuilt from a newer file, or a source added after
    the address was first tried): at most `limit` runs per call, so one refresh never waits long on the network. Quiet: a Triage task appears only when an owner,
    registrant or mailing address connects to the case, or when an address's county owner has changed since the last run. Returns {"ran", "proposed", "waiting"}, {} when
    there is no source, or {"off": True} when the case has turned automatic runs off."""
    if not settings(case_dir)["automatic"]:
        return {"off": True}
    srcs = parcels.load_sources(case_dir)
    if not srcs:
        return {}
    _ensure(con)
    todo = [r[0] for r in con.execute("SELECT id FROM entities WHERE type='Address' AND id NOT IN (SELECT entity_id FROM address_workflow) ORDER BY name")]
    built = {}
    for sp in srcs:
        if sp.get("type", "csv") == "csv":
            c = parcels.open_index(case_dir, sp["id"])
            if c is not None:
                built[sp["id"]] = parcels.info(c).get("built", "")[:10]; c.close()
    for eid, status, sid, b in con.execute("SELECT entity_id, status, source_id, built FROM address_workflow WHERE manual IN (0,1) AND status IN ('proposed','no-connection','no-match','no-source')").fetchall():
        county = _county(con, eid)
        if status == "no-source" and county and parcels.source_for(case_dir, county, _state_of(con, eid)) is not None and (parcels.source_for(case_dir, county, _state_of(con, eid))["id"] in built or
                                                                                                                              parcels.source_for(case_dir, county, _state_of(con, eid)).get("type") in ("arcgis", "json")):
            todo.append(eid)
        elif status != "no-source" and sid in built and b and b != built[sid]:
            todo.append(eid)
    out = {"ran": 0, "proposed": 0, "waiting": max(0, len(todo) - limit)}
    for eid in todo[:limit]:
        try:
            r = run(con, case_dir, eid)
            out["ran"] += 1; out["proposed"] += 1 if r["status"] == "proposed" else 0
        except Exception as e:
            con.execute("INSERT OR REPLACE INTO address_workflow(entity_id,status,steps,ran) VALUES (?,?,?,?)", (eid, "error", json.dumps([{"step": "error", "ok": False, "detail": str(e)[:200]}]), store.today()))
    return out

def state(con, entity_id, case_dir=None):
    """The last run on an address, for the page: {status, county, steps, ev_id, action_id, manual, ran, sources, automatic} or None. `sources` is how fresh each county source is."""
    _ensure(con)
    r = con.execute("SELECT status, county, source_id, steps, ev_id, action_id, manual, ran FROM address_workflow WHERE entity_id=?", (entity_id,)).fetchone()
    extra = {"sources": parcels.freshness(case_dir), "automatic": settings(case_dir)["automatic"]} if case_dir else {}
    if r is None:
        return dict(extra, status="", steps=[]) if case_dir else None
    return {"status": r[0], "county": r[1], "source_id": r[2], "steps": json.loads(r[3] or "[]"), "ev_id": r[4], "action_id": r[5], "manual": bool(r[6]), "ran": r[7], **extra}
