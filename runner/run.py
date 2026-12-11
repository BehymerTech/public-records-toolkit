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

SAFE_NAME = re.compile(r"^[\w][\w.\- ]{0,120}$")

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
    (d / "text").mkdir()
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
    for t in ev.get("text") or []:
        (d / "text" / t["filename"]).write_text(t["text"])
    (d / "content.md").write_text(ev.get("content_md") or f"# {ev['title']}\n")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (d / "source.json").write_text(json.dumps({
        "ev_id": ev_id, "slug": d.name[8:], "type": ev.get("type", "document"), "source_tier": ev.get("tier") or spec["tier"],
        "url": ev.get("source_location", ""), "collected": ev.get("collected") or now[:10], "sha256": first_sha,
        "overall_status": "collected", "connector": spec["id"]}, indent=1))
    (d / "chain-of-custody.md").write_text(
        f"Collected by connector `{spec['id']}` at {now}.\nInputs: {json.dumps(inputs, sort_keys=True)}\n")
    files = sorted(p for p in d.rglob("*") if p.is_file() and p.name != "manifest.csv")
    with open(d / "manifest.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "sha256"])
        for p in files:
            w.writerow([p.relative_to(d).as_posix(), ingest.sha256(p)])
    return ev_id, d

def run(connector_dir, case_dir, inputs, accept_restricted=False, db_path=None, timeout=None):
    with RUN_LOCK:
        return _run(connector_dir, case_dir, inputs, accept_restricted, db_path, timeout)

def _run(connector_dir, case_dir, inputs, accept_restricted=False, db_path=None, timeout=None):
    spec = connector.load(connector_dir)
    if spec.get("kind") == "manual":
        raise ConnectorError(f"{spec['id']} is captured by hand: open Connectors, pick it and follow the steps, then upload what you saved")
    if spec["sensitivity"] == "restricted" and not accept_restricted:
        raise ConnectorError(f"{spec['id']} is a restricted connector: {spec.get('terms_note', '')} Re-run with --accept-restricted.")
    if timeout is None:                          # a connector that reads many records declares a longer limit (seconds, at most two hours)
        timeout = max(60, min(int(spec.get("timeout") or 300), 7200))
    absent = [] if inputs.get("fixture") else secrets.missing_required(case_dir, spec)      # an offline fixture run needs no token
    if absent:
        raise ConnectorError(f"{spec['id']} needs the {absent[0].get('label', absent[0]['name'])}: enter it under Settings, API tokens" + (f" (get one at {absent[0]['help_url']})" if absent[0].get("help_url") else ""))
    proc = subprocess.run(shlex.split(spec["fetch"]), cwd=spec["_dir"], input=json.dumps(inputs), capture_output=True, text=True, timeout=timeout, env=secrets.env_for(case_dir, spec))
    if proc.returncode != 0:
        raise ConnectorError(f"connector exited {proc.returncode}: {proc.stderr.strip()[:500]}")
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise ConnectorError(f"connector output is not JSON: {e}")
    validate(spec, doc, case_dir)
    ev_id, folder = write_evidence(case_dir, spec, doc, inputs)
    con = store.connect(db_path or Path(case_dir) / "datastore" / "case.db")
    ingest.ingest_evidence(con, case_dir, only={ev_id})
    loaded_from = f"connector:{spec['id']}"
    n = 0
    new_people = []
    for f in doc.get("facts") or []:
        if f["entity_type"] == "Person":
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
                       url=doc["evidence"].get("source_location", ""), tier=doc["evidence"].get("tier") or spec["tier"],
                       record_ref=f.get("record_ref", ""), match_basis=basis, loaded_from=loaded_from)
        n += 1
    try:                                                           # a name that matched nobody exactly but is close to someone: one identity-check task (never a merge)
        from datastore import aiqueue
        for eid in new_people:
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
    return {"ev_id": ev_id, "folder": str(folder), "facts": n, "board_notes": notes, **({"tag_problems": tag_note} if tag_note else {})}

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

def run_job(connector_dir, case_dir, inputs, timeout=None):
    """Run a `kind: job` connector: a maintenance task (such as a backup) that works on the case itself and records no evidence.
    It is given case_dir in its inputs, so only connectors that ship with the toolkit or that you wrote and placed in connectors/ should be jobs.
    Returns its short JSON summary."""
    spec = connector.load(connector_dir)
    if spec.get("kind") != "job":
        raise ConnectorError(f"{spec['id']} is not a job connector")
    if timeout is None:
        timeout = max(60, min(int(spec.get("timeout") or 300), 7200))
    with RUN_LOCK:                                   # nothing else writes to the case while a job copies it
        proc = subprocess.run(shlex.split(spec["fetch"]), cwd=spec["_dir"], input=json.dumps({**inputs, "case_dir": str(Path(case_dir).resolve())}), capture_output=True, text=True, timeout=timeout, env=secrets.env_for(case_dir, spec))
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
    inputs = config.validate_inputs(specs[cfg["connector"]], schedule.resolve_inputs(cfg["inputs"]))     # relative dates ({today-30d}) become real dates now
    if specs[cfg["connector"]].get("kind") == "job":
        return run_job(specs[cfg["connector"]]["_dir"], case_dir, inputs)
    if specs[cfg["connector"]].get("kind") == "transform":
        raise ConnectorError(f"{cfg['connector']} is a pipeline step, not something to run on its own")
    return run(specs[cfg["connector"]]["_dir"], case_dir, inputs, accept_restricted)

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
