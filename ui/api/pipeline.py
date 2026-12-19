"""API for the Collect page: the dropbox (upload, what is waiting, what happened) and a generated picture of every workflow.

The pictures are not drawn by hand: each is built from the case's saved connector configs (config/connectors/*.yaml), the connectors'
manifests and the pipeline definitions (config/pipelines/*.yaml), plus the run history, so a new config or pipeline shows up by itself.
Uploads go to <case>/dropbox/inbox and are processed at once in the background; the scheduler also sweeps the inbox every few minutes."""
import re, threading
from urllib.parse import urlparse
from runner import config, pipeline, schedule

def register(routes, ctx):
    def specs():
        return config.discover(ctx.connectors_dir)

    def kick(name=None):
        t = threading.Thread(target=lambda: pipeline.run_all(ctx.case_dir, ctx.connectors_dir, only=name, log=lambda m: print(m, flush=True)), name="pipeline-run", daemon=True)
        t.start()

    def capturing():
        """Web captures running now (datastore/capture.py), with the name of the record each is tied to."""
        from datastore import capture
        rows = capture.active(ctx.case_dir)
        if rows:
            from . import _db
            con = _db.ro(ctx)
            try:
                for r in rows:
                    n = con.execute("SELECT name FROM entities WHERE id=?", (r["entity_id"],)).fetchone() if r["entity_id"] else None
                    r["entity_name"] = n[0] if n else ""
            finally:
                con.close()
        return rows

    def state(ctx, m, body, q=None):
        pipeline.ensure_default(ctx.case_dir)
        sp = specs()
        pipes = []
        for p in pipeline.load_all(ctx.case_dir):
            pipes.append({**p, "stages": [{**s, "title": (sp.get(s["connector"]) or {}).get("title", "(connector not found)"), "kind": (sp.get(s["connector"]) or {}).get("kind", "source")} for s in p["stages"]]})
        return 200, {"pipelines": pipes, "counts": pipeline.counts(ctx.case_dir), "running": pipeline.PIPE_LOCK.locked(),
                     "folders": {f: pipeline.files(ctx.case_dir, f) for f in ("inbox", "processing", "processed", "failed", "duplicates")},
                     "events": pipeline.events(ctx.case_dir, 80)[::-1], "capturing": capturing()}

    def upload(ctx, m, body, q=None):
        if not isinstance(body, dict) or "raw" not in body:
            return 400, {"error": "send the file as the request body"}
        name = (q or {}).get("name") or body.get("filename") or "file"
        if not pipeline.is_zip(name) and not any(__import__("fnmatch").fnmatch(name.lower(), pat) for p in pipeline.load_all(ctx.case_dir) or [{"match": pipeline.DEFAULT_MATCH}] for pat in p["match"]):
            return 400, {"error": "that kind of file is not handled by any pipeline (PDF, image, text, office document or spreadsheet, email, web page or capture, audio or video, or a zip of them)"}
        if not body["raw"]:
            return 400, {"error": "the file is empty"}
        source = None
        if (q or {}).get("connector"):                       # captured by hand for a manual connector: record where from, taken from its manifest
            spec = specs().get(q["connector"])
            if spec is None or spec.get("kind") != "manual":
                return 400, {"error": "that is not a manual connector"}
            ref = " ".join(str(q.get("ref", "")).split())[:300]
            source = {"connector": spec["id"], "title": spec["title"], "url": (q.get("src") if spec["manual"].get("url_input") and re.match(r"^https://[^\s]+$", q.get("src", "")) else spec["manual"]["url"]), "ref": ref, "captured": __import__("datetime").date.today().isoformat()}
        stored = pipeline.accept(ctx.case_dir, name, body["raw"], source)
        kick()
        return 200, {"stored": stored}

    def run_now(ctx, m, body, q=None):
        if pipeline.PIPE_LOCK.locked():
            return 200, {"started": False, "message": "already running"}
        kick((body or {}).get("name"))
        return 200, {"started": True}

    def retry(ctx, m, body, q=None):
        name = pipeline.safe_name((body or {}).get("name", ""))
        src = pipeline.box(ctx.case_dir) / "failed" / name
        if not src.is_file():
            return 404, {"error": "no such failed file"}
        dest = pipeline.unique(pipeline.box(ctx.case_dir) / "inbox", name)
        src.rename(dest)
        e = src.with_name(src.name + ".error.txt")
        if e.exists():
            e.unlink()
        kick()
        return 200, {"queued": dest.name}

    def editor(ctx, m, body, q=None):
        pipeline.ensure_default(ctx.case_dir)
        sp = specs()
        conns = [{"id": c["id"], "title": c.get("title", c["id"]), "kind": c.get("kind", "source"), "inputs": [{"name": i["name"], "required": bool(i.get("required")), "note": i.get("note", ""), "type": i.get("type", "")} for i in c.get("inputs") or []]}
                 for c in sp.values() if c.get("kind") != "manual"]
        return 200, {"pipelines": pipeline.load_all(ctx.case_dir), "connectors": sorted(conns, key=lambda c: (c["kind"] != "transform", c["id"])), "placeholders": list(pipeline.PLACEHOLDERS)}

    def save_pipe(ctx, m, body, q=None):
        b = dict(body or {})
        creating = not m.groups()
        if m.groups():
            b["name"] = m.group(1)
        try:
            return 200, {"saved": pipeline.save(ctx.case_dir, b, specs(), creating=creating)}
        except pipeline.PipelineError as e:
            return 400, {"error": str(e)}

    def delete_pipe(ctx, m, body, q=None):
        names = [p["name"] for p in pipeline.load_all(ctx.case_dir)]
        if m.group(1) not in names:
            return 404, {"error": "no such workflow"}
        if len(names) <= 1:
            return 400, {"error": "keep at least one workflow, or the dropbox has nowhere to send files"}
        return (200, {"ok": True}) if pipeline.delete(ctx.case_dir, m.group(1)) else (404, {"error": "no such workflow"})

    def flows(ctx, m, body, q=None):
        sp = specs()
        sts = {s["name"]: s for s in schedule.statuses(ctx.case_dir, ctx.connectors_dir)}
        out = []
        for cfg in config.list_configs(ctx.case_dir):
            spec = sp.get(cfg["connector"])
            st = sts.get(cfg["name"], {})
            src = ""
            for v in (cfg.get("inputs") or {}).values():
                if isinstance(v, str) and v.startswith("http"):
                    src = urlparse(v).netloc; break
            if not src:
                src = ", ".join(f"{k}: {str(v)[:40]}" for k, v in list((cfg.get("inputs") or {}).items())[:2])
            emits = (spec or {}).get("emits") or {}
            records = []
            if emits.get("facts"):
                records.append(f"{len(emits['facts'])} kinds of facts")
            if emits.get("board_notes"):
                records.append("board notes: " + ", ".join(n["kind"] for n in emits["board_notes"]))
            steps = [{"type": "source", "label": src or "source", "sub": "public source"},
                     {"type": "connector", "label": (spec or {}).get("title", cfg["connector"])[:70], "sub": cfg["connector"] + (" (missing)" if spec is None else "")},
                     {"type": "evidence", "label": "Evidence", "sub": "originals, hashes, text"},
                     {"type": "records", "label": "Records", "sub": "; ".join(records) or "evidence only"},
                     {"type": "tags", "label": "Tags", "sub": "rules re-applied"}]
            if cfg["connector"] == "tool-nextcloud-inbox":
                i = cfg.get("inputs") or {}
                steps = [{"type": "source", "label": "Nextcloud", "sub": f"{urlparse(str(i.get('url', ''))).netloc} · {i.get('folder', '')}"[:70]},
                         steps[1], {"type": "dropbox", "label": "Dropbox", "sub": "filed like an upload"},
                         {"type": "evidence", "label": "Evidence", "sub": "with where it came from"},
                         {"type": "records", "label": "Nextcloud", "sub": "left in place" if str(i.get("after", "move")).lower() == "leave" else f"moved to {i.get('processed_folder') or 'Processed'}"}]
            elif (spec or {}).get("kind") == "job":
                keep = (cfg.get("inputs") or {}).get("keep", "3")
                steps = [{"type": "records", "label": "This case", "sub": (cfg.get("inputs") or {}).get("include", "database, config, photos")},
                         steps[1], {"type": "backups", "label": "Backups", "sub": f"newest {keep} kept in {(cfg.get('inputs') or {}).get('dest', 'backups')}"}]
            if (spec or {}).get("kind") == "manual":
                steps = [{"type": "manual", "label": "You capture it", "sub": urlparse(spec["manual"]["url"]).netloc}, {"type": "dropbox", "label": "Dropbox", "sub": "upload what you saved"},
                         {"type": "transform", "label": "Read and evidence", "sub": "OCR, pay records, original kept"}, {"type": "records", "label": "Evidence item", "sub": "with where it came from"}]
            out.append({"id": cfg["name"], "kind": "connector", "title": cfg["name"], "schedule": st.get("schedule", "manual"), "last_run": st.get("last_run"), "last_status": st.get("last_status"),
                        "last_error": st.get("last_error"), "next_due": st.get("next_due"), "blocked": st.get("blocked"),
                        "at": st.get("at", ""), "steps": steps})
        counts = pipeline.counts(ctx.case_dir) if (pipeline.box(ctx.case_dir)).exists() else {}
        for p in pipeline.load_all(ctx.case_dir):
            ev = [e for e in pipeline.events(ctx.case_dir, 400) if e.get("pipeline") == p["name"] and e.get("stage") == "*" and e.get("status") in ("done", "failed")]
            steps = [{"type": "dropbox", "label": "Dropbox", "sub": f"{counts.get('inbox', 0)} waiting", "n": counts.get("inbox", 0)}]
            for s in p["stages"]:
                spec = sp.get(s["connector"]) or {}
                steps.append({"type": "transform" if spec.get("kind") == "transform" else "connector", "label": spec.get("title", s["connector"])[:70], "sub": s["connector"]})
            steps.append({"type": "evidence", "label": "Evidence", "sub": f"{counts.get('processed', 0)} filed, {counts.get('failed', 0)} failed"})
            out.append({"id": p["name"], "kind": "pipeline", "title": p["title"], "schedule": "automatic", "last_run": ev[-1]["ts"] if ev else None, "last_status": ev[-1]["status"] if ev else None,
                        "steps": steps})
        return 200, out

    routes.add("GET", r"/api/dropbox", state)
    routes.add("POST", r"/api/dropbox", upload)
    routes.add("POST", r"/api/dropbox/run", run_now)
    routes.add("POST", r"/api/dropbox/retry", retry)
    routes.add("GET", r"/api/workflows", flows)
    routes.add("GET", r"/api/pipelines", editor)
    routes.add("POST", r"/api/pipelines", save_pipe)
    routes.add("PUT", r"/api/pipelines/([a-z0-9][a-z0-9_-]{0,60})", save_pipe)
    routes.add("DELETE", r"/api/pipelines/([a-z0-9][a-z0-9_-]{0,60})", delete_pipe)
