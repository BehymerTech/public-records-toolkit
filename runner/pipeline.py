"""Pipelines: a dropbox folder whose files are passed through a chain of connectors automatically. Standard library plus PyYAML.

    <case>/config/pipelines/pdf-dropbox.yaml
        pipeline: pdf-dropbox
        title: PDFs and images to searchable evidence
        match: ["*.pdf", "*.png", "*.jpg", "*.jpeg", "*.tif", "*.tiff", "*.txt", "*.md", "*.csv", "*.tsv", "*.json", "*.html", "*.htm", "*.wacz"]
        stages:
          - {id: text,     connector: tool-pdf-ocr,       inputs: {file: "{file}", work_dir: "{work_dir}"}}
          - {id: pay,      connector: tool-pay-history,   inputs: {file: "{file}", work_dir: "{work_dir}"}}   # optional: pay records in HR lists
          - {id: sos,      connector: tool-sos-filings,   inputs: {file: "{file}", work_dir: "{work_dir}"}}   # optional: dated Ohio Secretary of State filings
          - {id: linkedin, connector: tool-linkedin-profile, inputs: {file: "{file}", work_dir: "{work_dir}"}}   # optional: a saved LinkedIn profile page
          - {id: evidence, connector: tool-file-evidence, inputs: {file: "{file}", work_dir: "{work_dir}", provided_by: "{provided_by}", source_url: "{source_url}"}}

Folders under <case>/dropbox/:  inbox/ (drop files here)  processing/  processed/ (named EV-NNNN--original name)  failed/ (with the reason)
duplicates/ (older runs only: a file with the same SHA-256 is no longer kept; the log records it)  work/ (each file's extracted text, kept).
A stage is a connector. A `transform` connector writes working files to {work_dir}; a normal connector is run by the runner and records an
evidence item. Placeholders in a stage's inputs: {file} (the file, inside the dropbox), {name}, {sha}, {work_dir}, {ev_id} (from an earlier stage).
Every step is appended to <case>/runs/pipeline.jsonl, which the Workflows page reads. run_all() is called by the web server's scheduler
and right after an upload; processing is one file at a time.
"""
import datetime, fnmatch, hashlib, json, re, shutil, sqlite3, threading
from pathlib import Path
import yaml

from . import config, run as runner

FOLDERS = ("inbox", "processing", "processed", "failed", "duplicates", "work")
DEFAULT_MATCH = ["*.pdf", "*.png", "*.jpg", "*.jpeg", "*.tif", "*.tiff", "*.txt", "*.md", "*.csv", "*.tsv", "*.json", "*.html", "*.htm", "*.wacz"]
DEFAULT = {"pipeline": "pdf-dropbox", "title": "PDFs and images to searchable evidence",
           "match": DEFAULT_MATCH,
           "stages": [{"id": "text", "connector": "tool-pdf-ocr", "inputs": {"file": "{file}", "work_dir": "{work_dir}"}},
                      {"id": "pay", "connector": "tool-pay-history", "inputs": {"file": "{file}", "work_dir": "{work_dir}"}},
                      {"id": "sos", "connector": "tool-sos-filings", "inputs": {"file": "{file}", "work_dir": "{work_dir}"}},
                      {"id": "linkedin", "connector": "tool-linkedin-profile", "inputs": {"file": "{file}", "work_dir": "{work_dir}"}},
                      {"id": "evidence", "connector": "tool-file-evidence", "inputs": {"file": "{file}", "work_dir": "{work_dir}", "provided_by": "{provided_by}", "source_url": "{source_url}"}}]}
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")
PIPE_LOCK = threading.Lock()

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def box(case):
    return Path(case) / "dropbox"

def ensure_folders(case):
    for f in FOLDERS:
        (box(case) / f).mkdir(parents=True, exist_ok=True)

def pipelines_dir(case):
    return Path(case) / "config" / "pipelines"

def log_path(case):
    return Path(case) / "runs" / "pipeline.jsonl"

def ensure_default(case):
    """Create the standard pipeline the first time a case uses the dropbox."""
    d = pipelines_dir(case)
    if not any(d.glob("*.yaml")):
        d.mkdir(parents=True, exist_ok=True)
        (d / "pdf-dropbox.yaml").write_text(yaml.safe_dump(DEFAULT, sort_keys=False))
    ensure_folders(case)

PLACEHOLDERS = ("file", "name", "sha", "work_dir", "ev_id", "provided_by", "source_url")

class PipelineError(ValueError):
    pass

def validate(spec, connectors):
    """Check a workflow definition made by hand and return the clean dict that is saved. `connectors` is config.discover() output.
    Raises PipelineError with a message for the person editing it."""
    if not isinstance(spec, dict):
        raise PipelineError("a workflow is an object with a name, a title, file patterns and stages")
    name = str(spec.get("name") or "").strip()
    if not NAME.match(name):
        raise PipelineError("the name is lowercase letters, digits, hyphens or underscores (it is also the file name)")
    title = " ".join(str(spec.get("title") or name).split())[:120]
    match = [m.strip().lower() for m in (spec.get("match") or []) if str(m).strip()]
    if not match:
        raise PipelineError("list at least one file pattern, for example *.pdf")
    for m in match:
        if "/" in m or "\\" in m or len(m) > 40 or not re.fullmatch(r"[\w*?.\[\]-]+", m):
            raise PipelineError(f"file pattern {m!r}: use names like *.pdf or report-*.csv")
    stages = spec.get("stages") or []
    if not 1 <= len(stages) <= 20:
        raise PipelineError("a workflow has between 1 and 20 stages")
    out, seen, have_ev = [], set(), False
    for n, st in enumerate(stages, 1):
        sid = str((st or {}).get("id") or "").strip()
        if not NAME.match(sid) or sid in seen:
            raise PipelineError(f"stage {n}: give it a short unique id (lowercase letters, digits, hyphens)")
        seen.add(sid)
        cid = str(st.get("connector") or "")
        c = connectors.get(cid)
        if c is None or c.get("kind") == "manual":
            raise PipelineError(f"stage {sid}: {cid or 'no connector'!r} is not a connector a workflow can run")
        declared = {i["name"]: i for i in c.get("inputs") or []}
        inputs = {}
        for k, v in (st.get("inputs") or {}).items():
            if k not in declared:
                raise PipelineError(f"stage {sid}: {cid} has no input {k!r} (it takes: {', '.join(declared) or 'none'})")
            v = str(v).strip()
            if v:
                inputs[k] = v
            for ph in re.findall(r"\{(\w+)\}", v):
                if ph not in PLACEHOLDERS:
                    raise PipelineError(f"stage {sid}: unknown placeholder {{{ph}}} (use {', '.join('{' + x + '}' for x in PLACEHOLDERS)})")
                if ph == "ev_id" and not have_ev:
                    raise PipelineError(f"stage {sid}: {{ev_id}} is only known after a stage that records evidence has run")
        missing = [k for k, d in declared.items() if d.get("required") and k not in inputs]
        if missing:
            raise PipelineError(f"stage {sid}: {cid} needs {', '.join(missing)}")
        if c.get("kind") != "transform":
            have_ev = True
        out.append({"id": sid, "connector": cid, "inputs": inputs})
    if not have_ev:
        raise PipelineError("add a stage that records the file as evidence (for example tool-file-evidence); otherwise nothing is filed")
    return {"pipeline": name, "title": title, "match": match, "stages": out}

def save(case, spec, connectors, creating=False):
    clean = validate(spec, connectors)
    d = pipelines_dir(case)
    d.mkdir(parents=True, exist_ok=True)
    taken = {p["name"] for p in load_all(case)}
    if creating and clean["pipeline"] in taken:
        raise PipelineError("a workflow with that name already exists")
    path = next((p for p in d.glob("*.yaml") if (yaml.safe_load(p.read_text()) or {}).get("pipeline", p.stem) == clean["pipeline"]), d / f"{clean['pipeline']}.yaml")
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(clean, sort_keys=False))
    tmp.replace(path)
    event(case, pipeline=clean["pipeline"], file="", sha="", stage="*", status="edited", message="workflow definition saved")
    return clean

def delete(case, name):
    for p in pipelines_dir(case).glob("*.yaml"):
        if (yaml.safe_load(p.read_text()) or {}).get("pipeline", p.stem) == name:
            p.unlink()
            event(case, pipeline=name, file="", sha="", stage="*", status="edited", message="workflow deleted (files already filed are kept)")
            return True
    return False

def load_all(case):
    out = []
    for p in sorted(pipelines_dir(case).glob("*.yaml")):
        try:
            d = yaml.safe_load(p.read_text()) or {}
        except yaml.YAMLError:
            continue
        name = str(d.get("pipeline") or p.stem)
        if NAME.match(name) and isinstance(d.get("stages"), list) and d["stages"]:
            out.append({"name": name, "title": str(d.get("title") or name), "match": [str(x) for x in d.get("match") or DEFAULT_MATCH], "stages": [
                {"id": str(s.get("id")), "connector": str(s.get("connector")), "inputs": s.get("inputs") or {}} for s in d["stages"] if isinstance(s, dict)]})
    return out

def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def event(case, **e):
    p = log_path(case)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps({"ts": now(), **e}) + "\n")

def events(case, limit=200):
    p = log_path(case)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines()[-5000:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out[-limit:]

def done_shas(case):
    return {e["sha"]: e.get("ev_id", "") for e in events(case, 5000) if e.get("stage") == "*" and e.get("status") == "done" and e.get("sha")}

def safe_name(name):
    n = re.sub(r"[^\w.\- ]+", "_", Path(name).name).strip(". ") or "file"
    return n[:150]

def unique(dirpath, name):
    p = dirpath / name
    i = 1
    while p.exists():
        p = dirpath / f"{p.stem.split(' (')[0]} ({i}){Path(name).suffix}"
        i += 1
    return p

def accept(case, name, data, source=None):
    """Put an uploaded file in the inbox. Returns the stored name. `source` (optional dict: connector, title, url, ref) says where a person captured
    it; it is kept beside the file as <name>.source.json and ends up in the evidence item's chain of custody."""
    ensure_default(case)
    dest = unique(box(case) / "inbox", safe_name(name))
    dest.write_bytes(data)
    if source:
        dest.with_name(dest.name + ".source.json").write_text(json.dumps({k: str(source.get(k, ""))[:500] for k in ("connector", "title", "url", "ref", "captured")}))
    return dest.name

def waiting(case, pipe):
    inbox = box(case) / "inbox"
    return sorted(p for p in inbox.glob("*") if p.is_file() and not p.name.startswith(".") and not p.name.endswith(".source.json") and any(fnmatch.fnmatch(p.name.lower(), m) for m in pipe["match"]))

_INFLIGHT = {}
_LOCK = threading.Lock()

def filed_as(case, sha):
    """The evidence item that already holds a file with this SHA-256: any original file in the evidence table (however it was filed: dropbox, connector, manual capture),
    else a finished dropbox run from the log. '' when nothing matches."""
    db = Path(case) / "datastore" / "case.db"
    if db.exists():
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            r = con.execute("SELECT ev_id FROM evidence_files WHERE sha256=? AND role='original' ORDER BY ev_id LIMIT 1", (sha,)).fetchone() \
                or con.execute("SELECT ev_id FROM evidence WHERE original_sha256=? ORDER BY ev_id LIMIT 1", (sha,)).fetchone()
            if r:
                return r[0]
        except sqlite3.Error:
            pass
        finally:
            con.close()
    return done_shas(case).get(sha, "")

def process_file(case, connectors_root, pipe, path):
    """Run one file through every stage. Returns {'status': done|failed|duplicate, ...}.
    The file is hashed first. A file whose content is already filed (or is being processed right now) is not stored again and not read: it is deleted from the
    inbox and the log records that it was a duplicate, with the evidence item it matches."""
    specs = config.discover(connectors_root)
    sha = sha256(path)
    name = path.name
    with _LOCK:
        busy = sha in _INFLIGHT
        orig = "" if busy else filed_as(case, sha)
        if not busy and not orig:
            _INFLIGHT[sha] = name
    if busy or orig:
        path.unlink(missing_ok=True)
        path.with_name(path.name + ".source.json").unlink(missing_ok=True)
        msg = f"same content as {orig}; not stored again" if orig else f"same content as {_INFLIGHT.get(sha, 'a file')} being processed now; not stored again"
        event(case, pipeline=pipe["name"], file=name, sha=sha, stage="*", status="duplicate", ev_id=orig, message=msg)
        return {"status": "duplicate", "file": name, "ev_id": orig}
    try:
        return _process_stages(case, specs, pipe, path, sha, name)
    finally:
        with _LOCK:
            _INFLIGHT.pop(sha, None)

def _process_stages(case, specs, pipe, path, sha, name):
    work = box(case) / "work" / sha[:12]
    work.mkdir(parents=True, exist_ok=True)
    held = unique(box(case) / "processing", name)
    shutil.move(str(path), held)
    side = path.with_name(path.name + ".source.json")
    src = {}
    if side.exists():
        try:
            src = json.loads(side.read_text())
        except ValueError:
            src = {}
        shutil.move(str(side), work / "source.json")
    provided = f"captured by hand per connector {src['connector']} ({src.get('title', '')}); source page {src.get('url', '')}; {src.get('ref', '')}".strip(" ;") if src.get("connector") else ""
    ctx = {"file": str(held), "name": name, "sha": sha, "work_dir": str(work), "ev_id": "", "provided_by": provided, "source_url": src.get("url", "")}
    event(case, pipeline=pipe["name"], file=name, sha=sha, stage="*", status="running")
    stage_id = "*"
    try:
        for st in pipe["stages"]:
            stage_id = st["id"]
            spec = specs.get(st["connector"])
            if spec is None:
                raise runner.ConnectorError(f"stage {st['id']}: no connector {st['connector']!r}")
            inputs = {k: (re.sub(r"\{(\w+)\}", lambda m: ctx.get(m.group(1), m.group(0)), v) if isinstance(v, str) else v) for k, v in (st.get("inputs") or {}).items()}
            if st["connector"] == "tool-file-evidence" and src.get("title") and "source_title" not in inputs:
                inputs["source_title"] = src["title"]                 # a capture names its evidence ("Instagram: X full capture") instead of the file name
            event(case, pipeline=pipe["name"], file=name, sha=sha, stage=st["id"], connector=st["connector"], status="running")
            if spec.get("kind") == "transform":
                res = runner.run_transform(spec["_dir"], case, inputs)
                msg = ", ".join(f"{k} {v}" for k, v in res.items() if k in ("pages", "text_pages", "ocr_pages", "unread_pages", "characters")) if isinstance(res, dict) else ""
                event(case, pipeline=pipe["name"], file=name, sha=sha, stage=st["id"], connector=st["connector"], status="done", message=msg)
            else:
                res = runner.run(spec["_dir"], case, inputs)
                ctx["ev_id"] = res["ev_id"]
                event(case, pipeline=pipe["name"], file=name, sha=sha, stage=st["id"], connector=st["connector"], status="done", ev_id=res["ev_id"], message=f"{res.get('facts', 0)} facts")
        dest = unique(box(case) / "processed", f"{ctx['ev_id']}--{name}" if ctx["ev_id"] else name)
        shutil.move(str(held), dest)
        event(case, pipeline=pipe["name"], file=name, sha=sha, stage="*", status="done", ev_id=ctx["ev_id"])
        return {"status": "done", "file": name, "ev_id": ctx["ev_id"]}
    except Exception as e:
        dest = unique(box(case) / "failed", name)
        if held.exists():
            shutil.move(str(held), dest)
        dest.with_name(dest.name + ".error.txt").write_text(f"{now()}\n{e}\n")
        event(case, pipeline=pipe["name"], file=name, sha=sha, stage=stage_id, status="failed", message=str(e)[:400])
        event(case, pipeline=pipe["name"], file=name, sha=sha, stage="*", status="failed", message=str(e)[:400])
        return {"status": "failed", "file": name, "error": str(e)[:400]}

def run_all(case, connectors_root, only=None, log=print):
    """Process everything waiting in every pipeline's inbox. Safe to call often: it does nothing when the inbox is empty."""
    if not (box(case) / "inbox").is_dir() or not PIPE_LOCK.acquire(blocking=False):
        return []
    try:
        results = []
        for pipe in load_all(case):
            if only and pipe["name"] != only:
                continue
            for f in waiting(case, pipe):
                results.append(process_file(case, connectors_root, pipe, f))
                log(f"pipeline {pipe['name']}: {results[-1]['status']} {f.name}")
        return results
    finally:
        PIPE_LOCK.release()

def counts(case):
    out = {}
    for f in FOLDERS:
        d = box(case) / f
        out[f] = sum(1 for p in d.glob("*") if p.is_file() and not p.name.endswith((".error.txt", ".source.json"))) if f != "work" else sum(1 for p in d.glob("*") if p.is_dir())
    return out

def files(case, folder, limit=100):
    d = box(case) / folder
    rows = []
    for p in sorted(d.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True)[:limit]:
        if p.is_file() and not p.name.endswith((".error.txt", ".source.json")):
            err = p.with_name(p.name + ".error.txt")
            rows.append({"name": p.name, "size": p.stat().st_size, "modified": datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                         **({"error": err.read_text().split("\n", 1)[1].strip()[:300]} if err.exists() else {})})
    return rows
