"""Connector runner. Standard library plus PyYAML. Loads facts and board notes.

The runner, not the connector, writes evidence folders and datastore rows, so hashing, IDs and provenance are uniform.
A connector is a subprocess: it receives its inputs as JSON on stdin and prints one JSON document on stdout.
It never gets a case path and cannot write outside its own process.

usage: python3 -m runner.run CONNECTOR_DIR --case CASE_DIR --input key=value [--input ...] [--accept-restricted]
       python3 -m runner.run --config NAME --case CASE_DIR        (a config saved by the UI)
"""
import argparse, csv, datetime, hashlib, json, re, shlex, shutil, subprocess, sys, threading
from pathlib import Path
from datastore import ingest, layout, store
from . import connector, secrets

SAFE_NAME = re.compile(r"^[\w][\w.\- ()]{0,120}$")     # brackets allowed: the dropbox names a repeated file "name (1).pdf"

RUN_LOCK = threading.Lock()      # evidence IDs are handed out one at a time, so only one run may write at once (UI runs and scheduled runs share this)

class ConnectorError(Exception):
    pass

def next_ev_id(items_dir):
    """Next free EV number: one past the highest existing EV folder (never reuses an ID)."""
    nums = [int(m.group(1)) for p in items_dir.glob("EV-*") if (m := re.match(r"EV-(\d{4})", p.name))]
    return f"EV-{(max(nums) + 1 if nums else 1):04d}"

def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "item"

def dropbox_path(case_dir, p):
    """The file a connector asks the runner to copy into evidence, if it is inside <case>/dropbox/; otherwise None."""
    f = Path(p).resolve()
    box = (Path(case_dir) / "dropbox").resolve()
    return f if box in f.parents and f.is_file() else None

def validate(spec, doc, case_dir=None):
    ev = doc.get("evidence")
    if not isinstance(ev, dict) or not ev.get("title") or not ev.get("originals"):
        raise ConnectorError("output needs evidence.title and at least one evidence.originals entry")
    for o in ev["originals"]:
        if not SAFE_NAME.match(o.get("filename", "")) or "/" in o["filename"] or ".." in o["filename"]:
            raise ConnectorError(f"unsafe original filename: {o.get('filename')!r}")
        if sum(k in o for k in ("text", "content_b64", "copy_from")) != 1:
            raise ConnectorError("each original needs exactly one of text, content_b64 or copy_from")
        if "copy_from" in o and not (case_dir and dropbox_path(case_dir, o["copy_from"])):
            raise ConnectorError("copy_from must name an existing file inside the case's dropbox folder")
    allowed_notes = {n["kind"] for n in (spec["emits"].get("board_notes") or [])}
    for n in doc.get("board_notes") or []:
        if n.get("kind") not in allowed_notes:
            raise ConnectorError(f"board note kind {n.get('kind')!r} is not declared in connector.yaml emits")
        if not (n.get("meeting_date") and n.get("record_ref")):
            raise ConnectorError("every board note needs meeting_date and record_ref")
    for f in doc.get("facts") or []:
        key = (f.get("entity_type"), f.get("field"))
        if key not in spec["_allowed_facts"]:
            raise ConnectorError(f"fact {key} is not declared in connector.yaml emits")
        if not f.get("name"):
            raise ConnectorError("every fact needs a name")

def write_evidence(case_dir, spec, doc, inputs):
    ev = doc["evidence"]
    items = layout.evidence_items_dir(case_dir)
    items.mkdir(parents=True, exist_ok=True)
    ev_id = next_ev_id(items)
    d = items / f"{ev_id}-{slugify(ev['title'])}"
    (d / "originals").mkdir(parents=True)
    first_sha = ""
    for o in ev["originals"]:
        if "copy_from" in o:                                       # a file already in the dropbox: copied byte for byte, never read into memory
            shutil.copyfile(dropbox_path(case_dir, o["copy_from"]), d / "originals" / o["filename"])
            data = None
            first_sha = first_sha or ingest.sha256(d / "originals" / o["filename"])
            continue
        data = o["text"].encode() if "text" in o else __import__("base64").b64decode(o["content_b64"])
        (d / "originals" / o["filename"]).write_bytes(data)
        first_sha = first_sha or hashlib.sha256(data).hexdigest()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {"slug": d.name[8:], "type": ev.get("type", "document"), "tier": ev.get("tier") or spec["tier"], "source_location": ev.get("source_location", ""),
            "collected": ev.get("collected") or now[:10], "sha256": first_sha, "status": "collected"}
    # only the original files stay on disk; everything else about the item is recorded in the database (see ingest.record_evidence)
    return ev_id, d, meta


def run(connector_dir, case_dir, inputs, accept_restricted=False, db_path=None, timeout=None, config_name=None):
    with RUN_LOCK:
        return _run(connector_dir, case_dir, inputs, accept_restricted, db_path, timeout, config_name)

def entity_index(con):
    """Names a document may be matched against: people and businesses whose name belongs to exactly one record (a name shared by two records is never matched,
    because the document could mean either), at least two words and six characters long. [{"n": name, "t": type, "id": entity id}]."""
    from datastore import intake
    from datastore.names import not_a_person_name
    out = []
    waiting = intake.proposed(con)                                 # a record nobody has kept yet is not looked for in documents
    dup = {r[0] for r in con.execute("SELECT name_key FROM entities WHERE type='Person' AND name_key!='' GROUP BY name_key HAVING COUNT(*)>1")}
    from datastore import identity
    places, middles = identity.all_places(con), identity.all_middles(con)
    for eid, t, name, key in list(con.execute("SELECT id, type, name, name_key FROM entities WHERE type IN ('Person','Business')")):
        if len(name) < 6 or len(name.split()) < 2 or (t == "Person" and key in dup) or eid in waiting or (t == "Person" and not_a_person_name(name)):
            continue
        if t == "Business" and con.execute("SELECT COUNT(*) FROM entities WHERE type='Business' AND name=?", (name,)).fetchone()[0] > 1:
            continue
        out.append({"n": name, "t": t, "id": eid, **({"z": sorted(places[eid])} if eid in places else {}), **({"m": sorted(middles[eid])} if eid in middles else {})})
    taken = {x["n"].lower() for x in out}
    for eid, t, name in con.execute("SELECT a.entity_id, e.type, a.alias FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type IN ('Person','Business')"):
        if len(name) >= 6 and len(name.split()) >= 2 and name.lower() not in taken and con.execute("SELECT COUNT(DISTINCT entity_id) FROM entity_aliases WHERE lower(alias)=?", (name.lower(),)).fetchone()[0] == 1 \
                and not con.execute("SELECT 1 FROM entities WHERE lower(name)=? AND id!=?", (name.lower(), eid)).fetchone():
            out.append({"n": name, "t": t, "id": eid})                # an acronym ("RCS") is too ambiguous to find in text; a longer alias is matched like the name
    return out

def known_businesses(con):
    """What the case holds about each business that carries an EIN, whichever source recorded it: {ein digits: {"_name": entity name, field: [values]}}."""
    out = {}
    for eid, name, ein in con.execute("SELECT e.id, e.name, f.value FROM entities e JOIN facts f ON f.entity_id=e.id WHERE e.type='Business' AND f.field='ein'"):
        digits = re.sub(r"\D", "", ein or "")
        if len(digits) != 9:
            continue
        rec = out.setdefault(digits, {"_name": name})
        for field, value in con.execute("SELECT field, value FROM facts WHERE entity_id=? AND field IN ('address','care_of','ntee_code','irs_ruling_year','irs_status','irs_subsection','irs_asset_amount','irs_income_amount','irs_revenue_amount','irs_revocation_date','irs_revocation_posted','irs_reinstatement_date')", (eid,)):
            rec.setdefault(field, [])
            if value not in rec[field]:
                rec[field].append(value)
    return out

def expand_inputs(spec, case_dir, inputs, db_path=None):
    """Fill in inputs that come from the case itself, for connectors that declare it (the connector never sees the case path):
      tag_people: {state_id_input, name_input}   the `tags` input (tag ids or names, comma separated) becomes the state IDs of the people carrying those tags,
                                                 and, for tagged people with no state ID recorded, their names (the connector looks them up by name);
      incremental: true                          adds `known`, the facts already recorded from this connector for each of those people, so only new records are fetched.
    Returns (inputs for the connector, a short description of who was selected)."""
    if spec.get("entity_index"):                                   # the connector matches names in a document against what the case already holds
        con = store.connect(db_path or Path(case_dir) / "datastore" / "case.db")
        try:
            from datastore import identity
            from datastore import newstitle
            inputs = {**inputs, "entities": entity_index(con), "case_area": sorted(identity.case_area(con)), "news_sites": newstitle.outlets(case_dir)}
        finally:
            con.close()
    if spec.get("cache_dir"):                                      # a folder in the case where the connector may keep what it downloaded (and the validators for the next check)
        d = Path(case_dir) / "datastore" / "cache" / spec["id"]
        d.mkdir(parents=True, exist_ok=True)
        inputs = {**inputs, "cache_dir": str(d)}
    if spec.get("known_businesses"):                               # the connector reports only what differs from what the case already holds about a business
        con = store.connect(db_path or Path(case_dir) / "datastore" / "case.db")
        try:
            inputs = {**inputs, "known": known_businesses(con)}
        finally:
            con.close()
    tp = spec.get("tag_people")
    if not tp or not str(inputs.get("tags") or "").strip():
        return inputs, ""
    con = store.connect(db_path or Path(case_dir) / "datastore" / "case.db")
    try:
        want = [t.strip().lower() for t in re.split(r"[,;\n]+", str(inputs["tags"])) if t.strip()]
        defs = {r[0].lower(): r[0] for r in con.execute("SELECT id FROM tag_defs")}
        defs.update({r[1].lower(): r[0] for r in con.execute("SELECT id, label FROM tag_defs")})
        unknown = [t for t in want if t not in defs]
        if unknown:
            raise ConnectorError(f"no such tag: {', '.join(unknown)} (create it under Entities, Manage tags)")
        ids = sorted({defs[t] for t in want})
        people = con.execute(f"""SELECT DISTINCT e.id, e.name FROM entities e JOIN entity_tags t ON t.entity_id=e.id
                                 WHERE e.type='Person' AND t.source!='suppressed' AND t.tag_id IN ({",".join("?" * len(ids))}) ORDER BY e.name""", ids).fetchall()
        sids, names, known = [], [], {}
        for eid, name in people:
            row = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='state_id' ORDER BY rowid LIMIT 1", (eid,)).fetchone()
            key = row[0] if row else name
            if row:
                sids.append(row[0])
            else:
                by = con.execute("SELECT value FROM facts WHERE entity_id=? AND field='birth_year' LIMIT 1", (eid,)).fetchone()
                names.append({"name": name, "birth_year": by[0] if by else ""})
            if spec.get("incremental"):
                known[key] = [list(r) for r in con.execute("SELECT field, value, note, record_ref FROM facts WHERE entity_id=? AND loaded_from=?", (eid, f"connector:{spec['id']}"))]
    finally:
        con.close()
    out = {k: v for k, v in inputs.items() if k != "tags"}
    si = tp.get("state_id_input", "state_ids")
    out[si] = " ".join(x for x in [str(out.get(si) or "").strip(), " ".join(sids)] if x)
    if names:
        out[tp.get("name_input", "names")] = names
    if spec.get("incremental"):
        out["known"] = known
    return out, f"{len(people)} tagged: {len(sids)} by state ID, {len(names)} by name"

def _run(connector_dir, case_dir, inputs, accept_restricted=False, db_path=None, timeout=None, config_name=None):
    spec = connector.load(connector_dir)
    if spec.get("kind") == "manual":
        raise ConnectorError(f"{spec['id']} is captured by hand: open Connectors, pick it and follow the steps, then upload what you saved")
    if spec["sensitivity"] == "restricted" and not accept_restricted:
        raise ConnectorError(f"{spec['id']} is a restricted connector: {spec.get('terms_note', '')} Re-run with --accept-restricted.")
    if timeout is None:                          # a connector that reads many records declares a longer limit (seconds, at most two hours)
        timeout = max(60, min(int(spec.get("timeout") or 300), 7200))
    absent = [] if inputs.get("fixture") else secrets.missing_required(case_dir, spec, config_name)      # an offline fixture run needs no token
    if absent:
        raise ConnectorError(missing_message(spec, absent[0], config_name))
    call_inputs, selected = expand_inputs(spec, case_dir, inputs, db_path)
    proc = subprocess.run(shlex.split(spec["fetch"]), cwd=spec["_dir"], input=json.dumps(call_inputs), capture_output=True, text=True, timeout=timeout, env=secrets.env_for(case_dir, spec, config_name))
    if proc.returncode != 0:
        raise ConnectorError(f"connector exited {proc.returncode}: {proc.stderr.strip()[:500]}")
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ConnectorError(f"connector output is not JSON: {e}")
    if doc.get("unchanged") and not doc.get("evidence"):           # nothing new since the last run: no evidence item, no facts
        return {"ev_id": "", "folder": "", "facts": 0, "board_notes": 0, "unchanged": True, "summary": f"nothing new{'; ' + selected if selected else ''}. {doc['unchanged']}"[:400]}
    validate(spec, doc, case_dir)
    ev_id, folder, meta = write_evidence(case_dir, spec, doc, inputs)
    con = store.connect(db_path or Path(case_dir) / "datastore" / "case.db")
    ingest.record_evidence(con, case_dir, ev_id, folder, meta, doc["evidence"].get("content_md") or f"# {doc['evidence']['title']}\n", doc["evidence"].get("text") or [],
                           [o["filename"] for o in doc["evidence"]["originals"]], connector=spec["id"], inputs=inputs)
    con.commit()
    store.rebuild_search(con)
    loaded_from = f"connector:{spec['id']}"
    n = 0
    new_people = []
    from datastore import intake
    from datastore.names import not_a_person_name
    before = intake.mark(con)
    not_names = set()
    from datastore.payrows import digits
    held_before = {}                                               # (person, field, date) -> what the case held before this run, so a line it already has is not added again
    for f in doc.get("facts") or []:
        if f["entity_type"] == "Person":
            if not f.get("state_id") and not_a_person_name(f["name"]) and not store.persons_named(con, f["name"]):
                not_names.add(f["name"])                   # "Riverton, OH" read as a person by a "Last, First" table reader: never a new person
                continue
            if f.get("known_only"):                        # a long public list: only people the case already holds, and only when the name fits exactly one
                hits = store.persons_named(con, f["name"])
                if len(hits) != 1:
                    continue
                k = (hits[0], f["field"], f.get("date") or "")
                if k not in held_before:
                    held_before[k] = {digits(r[0]) for r in con.execute("SELECT value FROM facts WHERE entity_id=? AND field=? AND COALESCE(date,'')=?", k)}
                if digits(f.get("value", "")) in held_before[k]:
                    continue
            eid, basis = store.person(con, f["name"], f.get("state_id", ""), ev_id, "", loaded_from)
            if basis == "name-only-new" and eid not in new_people:
                new_people.append(eid)
        else:
            m = f.get("match") or {}                       # an identifier the entity already carries (an entity number) beats its name
            found = con.execute("SELECT e.id FROM entities e JOIN facts x ON x.entity_id=e.id WHERE e.type=? AND x.field=? AND x.value=? LIMIT 2", (f["entity_type"], m.get("field"), m.get("value"))).fetchall() if m else []
            if len(found) == 1:
                eid, basis = found[0][0], m["field"]
            else:
                eid, basis = store.named(con, f["entity_type"], f["name"], "", ev_id), "name-exact"
        store.add_fact(con, eid, f["field"], f.get("value", ""), note=f.get("note", ""), date=f.get("date"), evidence=ev_id,
                       url=f.get("url") or doc["evidence"].get("source_location", ""), tier=doc["evidence"].get("tier") or spec["tier"],
                       record_ref=f.get("record_ref", ""), match_basis=basis, loaded_from=loaded_from)
        n += 1
    held = intake.note_created(con, before, spec["id"], ev_id)    # new records wait in one Triage list (NEW-RECORDS) for a person to keep or remove
    waiting = intake.proposed(con)
    try:                                                           # a name that matched nobody exactly but is close to someone: one identity-check task (never a merge)
        from datastore import aiqueue                              # (a held record gets its check when a person keeps it)
        for eid in [e for e in new_people if e not in waiting]:
            aiqueue.confirm_identity(con, eid, ev_id)
    except Exception:
        pass
    notes = 0
    board_id = None
    if doc.get("board"):                                           # the board these notes belong to, created and tied to its parent when new
        from datastore import boards
        b = doc["board"]
        board_id = boards.create(con, b if isinstance(b, str) else b.get("name", ""), "" if isinstance(b, str) else b.get("parent", ""))[0]
    for b in doc.get("board_notes") or []:
        store.upsert_board_note(con, loaded_from, b["record_ref"], b["kind"], b["meeting_date"], b.get("title", ""), b.get("body_md", ""),
                                b.get("meeting_type", ""), b.get("item_ref", ""), b.get("result", ""), evidence=ev_id,
                                mover=b.get("mover", ""), seconder=b.get("seconder", ""),
                                counts=(b.get("yes_n"), b.get("no_n"), b.get("abstain_n"), b.get("absent_n")),
                                ballots_json=json.dumps(b["ballots"], sort_keys=True) if isinstance(b.get("ballots"), dict) else "",
                                url=b.get("source_url") or doc["evidence"].get("source_location", ""),
                                tier=doc["evidence"].get("tier") or spec["tier"], board_id=board_id, event_kind=b.get("event_kind", ""))
        notes += 1
    tag_note = ""
    try:                                                            # new facts may change who carries a tag; a broken tags.yaml must not fail the run
        from datastore import employment
        done = employment.refresh_and_tag(con, case_dir)
        tag_note = "; ".join(done["problems"])[:300]
    except Exception as e:
        tag_note = f"tags not updated: {e}"[:300]
    con.commit()
    con.close()
    return {"ev_id": ev_id, "folder": str(folder), "facts": n, "board_notes": notes, **({"selected": selected} if selected else {}), **({"tag_problems": tag_note} if tag_note else {}),
            **({"new_records": held} if held else {}), **({"not_names": sorted(not_names)} if not_names else {})}

def run_transform(connector_dir, case_dir, inputs, timeout=None):
    """Run a `kind: transform` connector (a pipeline step that turns a file into text or other working files). It writes its results to the
    work_dir it was given and prints a short JSON summary; nothing is recorded as evidence here."""
    spec = connector.load(connector_dir)
    if spec.get("kind") != "transform":
        raise ConnectorError(f"{spec['id']} is not a transform connector")
    if timeout is None:
        timeout = max(60, min(int(spec.get("timeout") or 300), 7200))
    proc = subprocess.run(shlex.split(spec["fetch"]), cwd=spec["_dir"], input=json.dumps(inputs), capture_output=True, text=True, timeout=timeout, env=secrets.env_for(case_dir, spec))
    if proc.returncode != 0:
        raise ConnectorError(f"{spec['id']} exited {proc.returncode}: {(proc.stderr.strip() or proc.stdout.strip())[:500]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ConnectorError(f"{spec['id']} output is not JSON: {e}")

def missing_message(spec, s, config_name=None):
    where = f"enter it on the config {config_name} (Connectors)" if s.get("credential") else "enter it under Settings, API tokens"
    return f"{spec['id']} needs the {s.get('label', s['name'])}: {where}" + (f" (get one at {s['help_url']})" if s.get("help_url") else "")

def run_job(connector_dir, case_dir, inputs, timeout=None, config_name=None):
    """Run a `kind: job` connector: a maintenance task (such as a backup) that works on the case itself and records no evidence.
    It is given case_dir in its inputs, so only connectors that ship with the toolkit or that you wrote and placed in connectors/ should be jobs.
    Returns its short JSON summary."""
    spec = connector.load(connector_dir)
    if spec.get("kind") != "job":
        raise ConnectorError(f"{spec['id']} is not a job connector")
    if timeout is None:
        timeout = max(60, min(int(spec.get("timeout") or 300), 7200))
    absent = secrets.missing_required(case_dir, spec, config_name) if config_name else []
    if absent:
        raise ConnectorError(missing_message(spec, absent[0], config_name))
    with RUN_LOCK:                                   # nothing else writes to the case while a job copies it
        proc = subprocess.run(shlex.split(spec["fetch"]), cwd=spec["_dir"], input=json.dumps({**inputs, "case_dir": str(Path(case_dir).resolve())}), capture_output=True, text=True, timeout=timeout, env=secrets.env_for(case_dir, spec, config_name))
    if proc.returncode != 0:
        raise ConnectorError(f"{spec['id']} exited {proc.returncode}: {(proc.stderr.strip() or proc.stdout.strip())[:500]}")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ConnectorError(f"{spec['id']} output is not JSON: {e}")
    return {"summary": out.get("summary", ""), **out}

def run_config(case_dir, name, connectors_root, accept_restricted=False):
    """Run a saved connector instance (see runner/config.py)."""
    from . import config
    specs = config.discover(connectors_root)
    cfg = config.load(case_dir, name)
    if cfg["connector"] not in specs:
        raise ConnectorError(f"config {name!r} names unknown connector {cfg['connector']!r}")
    from . import schedule
    spec0 = specs[cfg["connector"]]
    inputs = config.validate_inputs(spec0, schedule.resolve_inputs(cfg["inputs"], spec=spec0, last=schedule.last_ok_date(case_dir, name)))     # relative dates ({today-30d}, {last_run}) become real dates now
    if specs[cfg["connector"]].get("kind") == "job":
        out = run_job(specs[cfg["connector"]]["_dir"], case_dir, inputs, config_name=name)
        if int(out.get("dropbox_added") or 0) > 0:               # a job that put files in the dropbox inbox (the Nextcloud inbox): file them now, not at the next sweep
            from . import pipeline
            done = pipeline.run_all(case_dir, connectors_root, log=lambda m: None)
            out["filed"] = [{"file": r.get("file") or r.get("name", ""), "status": r.get("status"), "ev_id": r.get("ev_id", "")} for r in done]
        return out
    if specs[cfg["connector"]].get("kind") == "transform":
        raise ConnectorError(f"{cfg['connector']} is a pipeline step, not something to run on its own")
    return run(specs[cfg["connector"]]["_dir"], case_dir, inputs, accept_restricted, config_name=name)

def run_once(case_dir, connector_id, raw_inputs, connectors_root, accept_restricted=False):
    """One-off run of a source connector with the inputs given now, without saving a config. Only connectors that need no setup beyond their inputs
    qualify (kind source, not captured by hand, every required secret already set). The evidence it records is the same as a saved run's."""
    from . import config, schedule
    specs = config.discover(connectors_root)
    spec = specs.get(connector_id)
    if spec is None:
        raise ConnectorError(f"no such connector: {connector_id}")
    why = once_blocked(case_dir, spec)
    if why:
        raise ConnectorError(why)
    inputs = config.validate_inputs(spec, schedule.resolve_inputs(raw_inputs or {}, spec=spec))
    if spec.get("kind") == "job":                                  # a job that says `once: true` (it takes its input from the page, like the web capture)
        return run_job(spec["_dir"], case_dir, inputs)
    return run(spec["_dir"], case_dir, inputs, accept_restricted)

def once_blocked(case_dir, spec):
    """Why a connector cannot be run once from the page, or '' when it can."""
    if spec.get("kind") == "manual":
        return "this source is captured by hand: follow the steps and upload what you save"
    if spec.get("kind") == "transform" or (spec.get("kind") == "job" and not spec.get("once")):
        return "this is a processing step, not a search; it runs from Collect"
    if any(c.get("required") for c in spec.get("credentials") or []):
        return "this connector's password belongs to a saved config: save a config with it, then run that"
    gone = [s["name"] for s in secrets.missing_required(case_dir, spec)]
    if gone:
        return "needs " + ", ".join(gone) + " set under Settings, API tokens"
    return ""

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("connector_dir", nargs="?", help="connector folder (omit when using --config)")
    ap.add_argument("--case", required=True)
    ap.add_argument("--input", action="append", default=[], help="key=value")
    ap.add_argument("--config", help="name of a saved config in <case>/config/connectors/")
    ap.add_argument("--connectors", default=str(Path(__file__).resolve().parents[1] / "connectors"))
    ap.add_argument("--accept-restricted", action="store_true")
    a = ap.parse_args()
    inputs = dict(i.split("=", 1) for i in a.input)
    try:
        if a.config:
            print(json.dumps(run_config(a.case, a.config, a.connectors, a.accept_restricted)))
        else:
            print(json.dumps(run(a.connector_dir, a.case, inputs, a.accept_restricted)))
    except ConnectorError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
