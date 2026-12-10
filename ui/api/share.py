"""API for the Share page: build a bundle of chosen people, facts and their original documents to hand to someone else.

The toolkit never sends anything. It builds the bundle (a summary in Markdown, a manifest with hashes, and the original files) and the
person sends it with their own mail program or device sharing. Birth dates are left out unless asked for. See ui/static/pages/share.js."""
import csv, datetime, io, re, zipfile
from ui.responses import Raw
from . import _db

MAX_FACTS, MAX_EVIDENCE, MAX_BYTES = 300, 40, 100 * 1024 * 1024
BIRTH = ("birth_date", "birth_year")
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
        if not entity_ids and not fact_ids:
            raise ValueError("choose at least one person or fact")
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
        ev_ids = list(dict.fromkeys([x for x in _ids(b.get("ev_ids"), MAX_EVIDENCE + 1) if EV_RE.fullmatch(x)] +
                                    [x for e in ents.values() for f in e["facts"] for x in EV_RE.findall(f["source_evidence"] or "")]))
        if len(ev_ids) > MAX_EVIDENCE:
            raise ValueError(f"these facts cite {len(ev_ids)} evidence items; choose fewer (at most {MAX_EVIDENCE})")
        evidence, total = [], 0
        for ev in ev_ids:
            r = con.execute("SELECT ev_id, title, type, tier, source_location, collected FROM evidence WHERE ev_id=?", (ev,)).fetchone()
            if r is None:
                continue
            files = [dict(x) for x in con.execute("SELECT id, path, role, size_bytes, sha256 FROM evidence_files WHERE ev_id=? AND role='original' ORDER BY path", (ev,))] if b.get("include_originals") else []
            total += sum(x["size_bytes"] for x in files)
            evidence.append({**dict(r), "files": files})
        names = unique_names([f["path"] for ev in evidence for f in ev["files"]])
        for f, n in zip([f for ev in evidence for f in ev["files"]], names):
            f["bundle_name"] = n
        if total > MAX_BYTES:
            raise ValueError(f"the originals add up to {total // 1048576} MB; the limit is {MAX_BYTES // 1048576} MB. Leave some out or share the folder another way")
        return {"entities": list(ents.values()), "evidence": evidence, "bytes": total, "skipped_birth": skipped_birth}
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
    out = [f"# Records shared on {today}", "", "Excerpts from a public-records case file. Each fact cites the evidence item it came from; check it against the original before relying on it.", ""]
    for e in sel["entities"]:
        out += [f"## {e['name']} ({e['type']})", ""]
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
    if sel["evidence"]:
        out += ["## Evidence", ""]
        for ev in sel["evidence"]:
            out += [f"- **{ev['ev_id']}** {ev['title']} ({ev['type']}, tier {ev['tier'] or 'n/a'}). Source: {ev['source_location'] or 'not recorded'}. Collected {ev['collected'] or 'n/a'}."]
            out += [f"  - original: `{x['bundle_name']}` (sha256 {x['sha256'][:16] or 'n/a'}…)" for x in ev["files"]]
        out.append("")
    return "\n".join(out)

def register(routes, ctx):
    def preview(ctx, m, body, q=None):
        try:
            sel = collect(ctx, body)
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"markdown": summary(sel), "people": len(sel["entities"]), "facts": sum(len(e["facts"]) for e in sel["entities"]),
                     "evidence": [{"ev_id": e["ev_id"], "title": e["title"], "files": len(e["files"])} for e in sel["evidence"]],
                     "bytes": sel["bytes"], "skipped_birth": sel["skipped_birth"]}

    def bundle(ctx, m, body, q=None):
        try:
            sel = collect(ctx, body)
        except ValueError as e:
            return 400, {"error": str(e)}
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
        name = f"share-{datetime.date.today().isoformat()}.zip"
        return 200, Raw(buf.getvalue(), "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})

    def facts(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"facts": []}
        try:
            e = con.execute("SELECT id, name, type FROM entities WHERE id=?", (m.group(1),)).fetchone()
            if e is None:
                return 404, {"error": "no such person"}
            rows = [dict(r) for r in con.execute("SELECT id, field, value, note, date, source_evidence FROM facts WHERE entity_id=? ORDER BY field, date DESC, value LIMIT ?", (e["id"], MAX_FACTS + 1))]
            return 200, {"entity": dict(e), "facts": rows[:MAX_FACTS], "capped": len(rows) > MAX_FACTS}
        finally:
            con.close()

    routes.add("POST", r"/api/share/preview", preview)
    routes.add("POST", r"/api/share/bundle", bundle)
    routes.add("GET", r"/api/share/facts/([0-9a-f-]{36})", facts)
