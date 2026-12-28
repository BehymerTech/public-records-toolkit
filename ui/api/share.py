"""API for the Share page: build a bundle of chosen people, facts and their original documents to hand to someone else.

The toolkit never sends anything. It builds the bundle (a summary in Markdown, a manifest with hashes, and the original files) and the
person sends it with their own mail program or device sharing. Full dates of birth are left out unless asked for (birth years are not). See ui/static/pages/share.js."""
import csv, datetime, hashlib, io, json, re, shutil, uuid, zipfile
from ui.responses import Raw
from datastore import caserules
from . import _db

MAX_FACTS, MAX_EVIDENCE, MAX_BYTES, HARD_MB = 300, 40, 100 * 1024 * 1024, 500
MAX_LINKS = 200
BIG_CAPTURE = 100 * 1024 * 1024     # a web capture (.wacz) larger than this is left out unless large captures are asked for
BIRTH = ("birth_date",)          # the full date only: a birth year is shared like any other fact
EV_RE = re.compile(r"EV-\d{4}")

def _ids(v, limit):
    return [str(x) for x in (v if isinstance(v, list) else [])][:limit]

def collect(ctx, body):
    """Resolve the selection into entities, facts and evidence (with files). Raises ValueError with a plain message."""
    b = body or {}
    con = _db.ro(ctx)
    if con is None:
        raise ValueError("this case has no datastore yet")
    try:
        entity_ids = _ids(b.get("entity_ids"), 50)
        fact_ids = _ids(b.get("fact_ids"), MAX_FACTS + 1)
        if len(fact_ids) > MAX_FACTS:
            raise ValueError(f"choose at most {MAX_FACTS} facts per bundle")
        link_ids = _ids(b.get("link_ids"), MAX_LINKS + 1)
        if len(link_ids) > MAX_LINKS:
            raise ValueError(f"choose at most {MAX_LINKS} connections per bundle")
        if not entity_ids and not fact_ids and not link_ids and not _ids(b.get("ev_ids"), 1):
            raise ValueError("choose at least one person, fact, connection or evidence item")
        ents = {}
        for i in entity_ids:
            r = con.execute("SELECT id, name, type, description FROM entities WHERE id=?", (i,)).fetchone()
            if r is None:
                raise ValueError("no such person: " + i)
            ents[r["id"]] = {**dict(r), "facts": [], "aliases": [a[0] for a in con.execute("SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY alias", (i,))]}
        include_birth = bool(b.get("include_birth"))
        skipped_birth = 0
        for fid in fact_ids:
            f = con.execute("SELECT f.id, f.entity_id, f.field, f.value, f.note, f.date, f.source_evidence, e.name, e.type, e.description FROM facts f JOIN entities e ON e.id=f.entity_id WHERE f.id=?", (fid,)).fetchone()
            if f is None:
                raise ValueError("no such fact: " + fid)
            if f["field"] in BIRTH and not include_birth:
                skipped_birth += 1
                continue
            e = ents.setdefault(f["entity_id"], {"id": f["entity_id"], "name": f["name"], "type": f["type"], "description": f["description"], "facts": [],
                                                 "aliases": [a[0] for a in con.execute("SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY alias", (f["entity_id"],))]})
            e["facts"].append(dict(f))
        # a chosen connection brings the documents that establish it (its own sources), not every item its notes mention
        links = []
        for lid in link_ids:
            r = con.execute("SELECT l.id, l.kind, l.status, l.source_evidence, l.a_entity_id, l.b_entity_id, a.name AS a_name, bb.name AS b_name "
                            "FROM links l JOIN entities a ON a.id=l.a_entity_id JOIN entities bb ON bb.id=l.b_entity_id WHERE l.id=?", (lid,)).fetchone()
            if r is None:
                raise ValueError("no such connection: " + lid)
            links.append(dict(r))
        # facts of a kind the case does not share (unless approved) are dropped first, so the documents only they cite stay out too
        pre = caserules.check(con, fields={f["field"] for e in ents.values() for f in e["facts"]}, signoffs=b.get("signoffs") or {})
        dropped = {f["id"] for e in ents.values() for f in e["facts"] if f["field"] in pre["fields"]}
        cited = [x for e in ents.values() for f in e["facts"] if f["id"] not in dropped for x in EV_RE.findall(f["source_evidence"] or "")]
        ev_ids = list(dict.fromkeys([x for x in _ids(b.get("ev_ids"), MAX_EVIDENCE + 1) if EV_RE.fullmatch(x)] +
                                    cited +
                                    [x for l in links for x in EV_RE.findall(l["source_evidence"] or "")]))
        if len(ev_ids) > MAX_EVIDENCE:
            raise ValueError(f"these facts cite {len(ev_ids)} evidence items; choose fewer (at most {MAX_EVIDENCE})")
        evidence, total = [], 0
        for ev in ev_ids:
            r = con.execute("SELECT ev_id, title, type, tier, source_location, collected FROM evidence WHERE ev_id=?", (ev,)).fetchone()
            if r is None:
                continue
            files = [dict(x) for x in con.execute("SELECT id, path, role, size_bytes, sha256 FROM evidence_files WHERE ev_id=? AND role='original' ORDER BY path", (ev,))] if b.get("include_originals") else []
            if b.get("include_originals") and not files:
                # older items keep the file as received (an API's JSON, a saved page, a transcription) as original.<ext> beside the item, recorded as text
                files = [dict(x) for x in con.execute("SELECT id, path, role, size_bytes, sha256 FROM evidence_files WHERE ev_id=? AND role='text' AND "
                                                      "(path LIKE '%/original.%' OR path = 'original.' || ltrim(ext, '.')) ORDER BY path", (ev,))]
            left_out = []
            if not b.get("large_captures"):                    # a very large web capture stays in the case unless asked for
                left_out = [{"name": x["path"].replace("\\", "/").split("/")[-1], "size_bytes": x["size_bytes"], "sha256": x["sha256"]}
                            for x in files if x["path"].lower().endswith(".wacz") and (x["size_bytes"] or 0) > BIG_CAPTURE]
                files = [x for x in files if not (x["path"].lower().endswith(".wacz") and (x["size_bytes"] or 0) > BIG_CAPTURE)]
            total += sum(x["size_bytes"] for x in files)
            evidence.append({**dict(r), "files": files, "left_out": left_out, "why": str((b.get("ev_notes") or {}).get(ev, ""))[:400]})
        names = unique_names([f["path"] for ev in evidence for f in ev["files"]])
        for f, n in zip([f for ev in evidence for f in ev["files"]], names):
            f["bundle_name"] = n
        # the case's handling rules (datastore/caserules.py): internal-only records stop the share, some need a recorded sign-off, rumors are labelled,
        # withheld words are blanked and a file whose text holds them is held back, withheld kinds of fact are left out
        texts = {}
        for ev in evidence:
            if ev["files"]:
                texts[ev["ev_id"]] = "\n".join(t[0] or "" for t in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND text_md IS NOT NULL", (ev["ev_id"],)))
        rules = caserules.check(con, entities=list(ents) + [x for l in links for x in (l["a_entity_id"], l["b_entity_id"])], evidence=[e["ev_id"] for e in evidence],
                                links=[l["id"] for l in links], file_texts=texts, signoffs=b.get("signoffs") or {},
                                fields={f["field"] for e in ents.values() for f in e["facts"]})
        withheld_facts = 0
        for e in ents.values():
            keep = [f for f in e["facts"] if f["field"] not in rules["fields"]]
            withheld_facts += len(e["facts"]) - len(keep); e["facts"] = keep
            e["rumor"] = rules["rumor"].get(("entity", e["id"]), "")
        for l in links:
            l["rumor"] = rules["rumor"].get(("link", l["id"]), "") or ("rumored (unconfirmed)" if l["status"] == "rumored" else "")
        for ev in evidence:
            ev["rumor"] = rules["rumor"].get(("evidence", ev["ev_id"]), "")
            if ev["ev_id"] in rules["held_files"]:
                total -= sum(x["size_bytes"] for x in ev["files"]); ev["files"], ev["held"] = [], True
            elif ev["ev_id"] in rules.get("reference_only", ()):
                total -= sum(x["size_bytes"] for x in ev["files"]); ev["files"], ev["reference"] = [], True
        try:
            limit = min(max(int(b.get("max_mb") or MAX_BYTES // 1048576), 1), HARD_MB) * 1048576          # raise it when the zip is downloaded, not mailed
        except (TypeError, ValueError):
            limit = MAX_BYTES
        if total > limit:
            raise ValueError(f"the originals add up to {total // 1048576} MB; the limit is {limit // 1048576} MB. Leave some out, raise the size limit (up to {HARD_MB} MB), or share the folder another way")
        return {"entities": list(ents.values()), "links": links, "evidence": evidence, "bytes": total, "skipped_birth": skipped_birth, "rules": rules, "withheld_facts": withheld_facts,
                "title": str(b.get("title") or "").strip()[:200], "narrative": str(b.get("narrative") or "").strip()[:20000]}
    finally:
        con.close()

def unique_names(paths):
    """The original file name of each path, for recipients. A repeated name gets " (2)", " (3)" before the extension (case-insensitive)."""
    taken, out = set(), []
    for path in paths:
        base = path.replace("\\", "/").split("/")[-1]
        stem, dot, ext = base.rpartition(".")
        stem, ext = (stem, "." + ext) if dot and stem else (base, "")
        name, n = base, 1
        while name.lower() in taken:
            n += 1
            name = f"{stem} ({n}){ext}"
        taken.add(name.lower())
        out.append(name)
    return out

def summary(sel):
    today = datetime.date.today().isoformat()
    out = [f"# {sel.get('title') or 'Records shared on ' + today}", ""]
    if sel.get("title"):
        out += [f"Shared on {today}.", ""]
    if sel.get("narrative"):
        out += [sel["narrative"], ""]
    out += ["Excerpts from a public-records case file. Each fact cites the evidence item it came from; check it against the original before relying on it.", ""]
    for e in sel["entities"]:
        out += [f"## {e['name']} ({e['type']})" + (f" [RUMOR: {e['rumor']}]" if e.get("rumor") else ""), ""]
        if e["aliases"]:
            out += ["Also known as: " + "; ".join(e["aliases"]), ""]
        if e["description"]:
            out += [e["description"], ""]
        if e["facts"]:
            out += ["| Field | Value | Date | Source | Note |", "|---|---|---|---|---|"]
            for f in e["facts"]:
                cell = lambda s: str(s or "").replace("|", "\\|").replace("\n", " ")
                out.append(f"| {cell(f['field'])} | {cell(f['value'])} | {cell(f['date'])} | {cell(f['source_evidence'])} | {cell(f['note'])} |")
            out.append("")
    if sel.get("links"):
        out += ["## Connections", "", "Each connection lists the evidence that establishes it. Status: confirmed, self-reported, unverified (not yet checked) or rumored.", ""]
        for l in sel["links"]:
            out += [f"- {l['a_name']} — {l['b_name']}: {l['kind']} ({l['status'] or 'unverified'})" + (f" [RUMOR: {l['rumor']}]" if l.get("rumor") else "")
                    + (f". Evidence: {l['source_evidence']}" if l["source_evidence"] else ". No evidence item is recorded for it.")]
        out.append("")
    if sel["evidence"]:
        out += ["## Evidence", ""]
        for ev in sel["evidence"]:
            out += [f"- **{ev['ev_id']}** {ev['title']} ({ev['type']}, tier {ev['tier'] or 'n/a'}). Source: {ev['source_location'] or 'not recorded'}. Collected {ev['collected'] or 'n/a'}."
                    + (f" [RUMOR: {ev['rumor']}]" if ev.get("rumor") else "") + (" The original is held back: it names something this case does not share." if ev.get("held") else "")
                    + (" Listed as a reference: the original stays with the case; the record can be obtained from its source." if ev.get("reference") else "")]
            out += [f"  - why it is here: {ev['why']}"] if ev.get("why") else []
            out += [f"  - original: `{x['bundle_name']}` (sha256 {x['sha256'][:16] or 'n/a'}…)" for x in ev["files"]]
            out += [f"  - not included: the web capture `{c['name']}` ({c['size_bytes'] // 1048576} MB, sha256 {(c['sha256'] or 'n/a')[:16]}…), too large to send this way; "
                    "it stays with the case and can be sent separately." for c in ev.get("left_out") or []]
        out.append("")
    r = sel.get("rules") or {}
    if r.get("signed"):
        out += ["## Cleared before sharing", ""] + [f"- {x['target_type']} {x['target_id']}" + (f" ({x['label']})" if x["label"] else "") + f": {x['signoff']}" for x in r["signed"]] + [""]
    if sel.get("withheld_facts"):
        out += [f"{sel['withheld_facts']} fact(s) of a kind this case does not share were left out.", ""]
    return caserules.redact("\n".join(out), r.get("terms") or [])[0]

def shares_dir(ctx):
    d = ctx.case_dir / "shares"
    d.mkdir(exist_ok=True)
    return d

def build_zip(ctx, sel):
    root = ctx.case_dir.resolve()
    buf, manifest = io.BytesIO(), io.StringIO()
    w = csv.writer(manifest); w.writerow(["path_in_bundle", "ev_id", "sha256", "size_bytes"])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("SUMMARY.md", summary(sel))
        for ev in sel["evidence"]:
            for f in ev["files"]:
                p = (ctx.case_dir / f["path"]).resolve()
                if root not in p.parents or not p.is_file():          # a stored path must stay inside the case folder
                    continue
                name = f"originals/{f['bundle_name']}"
                z.write(p, name)
                w.writerow([name, ev["ev_id"], f["sha256"], f["size_bytes"]])
        z.writestr("MANIFEST.csv", manifest.getvalue())
    return buf.getvalue()

def register(routes, ctx):
    def preview(ctx, m, body, q=None):
        try:
            sel = collect(ctx, body)
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"markdown": summary(sel), "people": len(sel["entities"]), "facts": sum(len(e["facts"]) for e in sel["entities"]),
                     "evidence": [{"ev_id": e["ev_id"], "title": e["title"], "files": len(e["files"]), "left_out": len(e["left_out"])} for e in sel["evidence"]], "links": len(sel["links"]),
                     "bytes": sel["bytes"], "skipped_birth": sel["skipped_birth"], "withheld_facts": sel["withheld_facts"],
                     "rules": {k: sel["rules"][k] for k in ("blocked", "needs_signoff", "signed", "may_release", "held_files", "reference_only")}, "refusal": caserules.refusal(sel["rules"])}

    def bundle(ctx, m, body, q=None):
        try:
            sel = collect(ctx, body)
        except ValueError as e:
            return 400, {"error": str(e)}
        if caserules.refusal(sel["rules"]):
            return 400, {"error": caserules.refusal(sel["rules"]), "rules": {k: sel["rules"][k] for k in ("blocked", "needs_signoff", "signed", "may_release", "held_files")}}
        name = f"share-{datetime.date.today().isoformat()}.zip"
        return 200, Raw(build_zip(ctx, sel), "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})

    def create(ctx, m, body, q=None):
        """Save a named share: the zip is built now and kept, so what was sent can be shown again exactly."""
        if not str((body or {}).get("title") or "").strip():
            return 400, {"error": "give the share a title"}
        try:
            sel = collect(ctx, body)
        except ValueError as e:
            return 400, {"error": str(e)}
        if caserules.refusal(sel["rules"]):
            return 400, {"error": caserules.refusal(sel["rules"]), "rules": {k: sel["rules"][k] for k in ("blocked", "needs_signoff", "signed", "may_release", "held_files")}}
        data = build_zip(ctx, sel)
        sid = uuid.uuid4().hex[:12]
        d = shares_dir(ctx) / sid
        d.mkdir(parents=True)
        (d / "share.zip").write_bytes(data)
        rec = {"id": sid, "title": sel["title"], "created": datetime.datetime.now().isoformat(timespec="seconds"), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
               "people": len(sel["entities"]), "facts": sum(len(e["facts"]) for e in sel["entities"]), "evidence": [e["ev_id"] for e in sel["evidence"]],
               "files": sum(len(e["files"]) for e in sel["evidence"]), "narrative": sel["narrative"]}
        (d / "share.json").write_text(json.dumps(rec, indent=1))
        (d / "SUMMARY.md").write_text(summary(sel))
        if sel["rules"]["signed"]:
            from datastore import store
            from .. import who
            con = store.connect(_db.path(ctx))
            try:
                caserules.record_signoffs(con, sel["rules"]["signed"], f"share {sid} ({sel['title']})", who.name()); con.commit()
            finally:
                con.close()
        return 200, rec

    def saved(ctx, m, body, q=None):
        out = []
        for f in sorted(shares_dir(ctx).glob("*/share.json"), reverse=True):
            try:
                out.append(json.loads(f.read_text()))
            except ValueError:
                continue
        return 200, {"shares": sorted(out, key=lambda r: r.get("created", ""), reverse=True)}

    def download(ctx, m, body, q=None):
        f = shares_dir(ctx) / m.group(1) / "share.zip"
        if not f.is_file():
            return 404, {"error": "no such share"}
        rec = json.loads((f.parent / "share.json").read_text())
        slug = re.sub(r"[^A-Za-z0-9]+", "-", rec.get("title", "share")).strip("-").lower()[:60] or "share"
        return 200, Raw(f.read_bytes(), "application/zip", {"Content-Disposition": f'attachment; filename="{slug}-{rec["created"][:10]}.zip"'})

    def remove(ctx, m, body, q=None):
        d = shares_dir(ctx) / m.group(1)
        if not d.is_dir():
            return 404, {"error": "no such share"}
        shutil.rmtree(d)
        return 200, {"ok": True}

    def facts(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"facts": []}
        try:
            e = con.execute("SELECT id, name, type FROM entities WHERE id=?", (m.group(1),)).fetchone()
            if e is None:
                return 404, {"error": "no such person"}
            rows = [dict(r) for r in con.execute("SELECT id, field, value, note, date, source_evidence FROM facts WHERE entity_id=? ORDER BY field, date DESC, value LIMIT ?", (e["id"], MAX_FACTS + 1))]
            links = [dict(r) for r in con.execute(
                "SELECT l.id, l.kind, l.status, l.source_evidence, CASE WHEN l.a_entity_id=?1 THEN bb.name ELSE a.name END AS other, "
                "CASE WHEN l.a_entity_id=?1 THEN bb.type ELSE a.type END AS other_type FROM links l JOIN entities a ON a.id=l.a_entity_id "
                "JOIN entities bb ON bb.id=l.b_entity_id WHERE ?1 IN (l.a_entity_id, l.b_entity_id) ORDER BY other, l.kind LIMIT ?2", (e["id"], MAX_LINKS + 1))]
            return 200, {"entity": dict(e), "facts": rows[:MAX_FACTS], "capped": len(rows) > MAX_FACTS, "links": links[:MAX_LINKS], "links_capped": len(links) > MAX_LINKS}
        finally:
            con.close()

    routes.add("POST", r"/api/share/preview", preview)
    routes.add("POST", r"/api/share/bundle", bundle)
    routes.add("POST", r"/api/share/create", create)
    routes.add("GET", r"/api/share/saved", saved)
    routes.add("GET", r"/api/share/saved/([0-9a-f]{12})/zip", download)
    routes.add("DELETE", r"/api/share/saved/([0-9a-f]{12})", remove)
    routes.add("GET", r"/api/share/facts/([0-9a-f-]{36})", facts)
