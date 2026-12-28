"""Packets: chosen findings turned into a report for someone outside the case (counsel, a reporter, an agency), with what each finding rests on
and the chain of custody of every evidence item it cites. Standard library only (Chrome or Chromium, when present, prints the PDF).

    REPORT.md / REPORT.html / REPORT.pdf   the findings in the order chosen, each with its subject, status, detail, the findings it rests on and its
                                           sources as numbered evidence references (E1, E2 ...); then an evidence appendix: title, tier, where it came
                                           from, when collected, the SHA-256 of each original and its chain of custody
    CUSTODY.csv                            every custody event of every cited item
    MANIFEST.csv                           every file in the packet with its SHA-256
    originals/                             the original files, when asked for

The case rules (datastore/caserules.py) apply as they do to a share: an internal-only finding, subject or evidence item stops the packet; counsel-first
and ask-first ones need a typed sign-off (printed in the report and logged on the rule); rumors are labelled; withheld words are blanked and an
original holding them stays behind. Nothing is sent: the packet is saved in the case under packets/ for the person to hand over."""
import csv, datetime, hashlib, html, io, json, re, shutil, subprocess, tempfile, uuid, zipfile
from pathlib import Path
from . import caserules, store

EV_RE = re.compile(r"EV-\d{4}")
MAX_FINDINGS, MAX_EVIDENCE, MAX_BYTES = 100, 120, 300 * 1024 * 1024
AUDIENCES = ("counsel", "a reporter", "an agency", "the board", "internal review", "")

def _rows(con, sql, args=()):
    cur = con.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]

def collect(con, finding_ids, signoffs=None, include_originals=False):
    """The findings, what they rest on, their evidence, and what the case rules say. Raises ValueError with a plain message."""
    ids = [str(x) for x in (finding_ids or [])][:MAX_FINDINGS + 1]
    if not ids:
        raise ValueError("choose at least one finding")
    if len(ids) > MAX_FINDINGS:
        raise ValueError(f"a packet holds at most {MAX_FINDINGS} findings")
    findings = []
    for fid in dict.fromkeys(ids):
        f = _rows(con, """SELECT f.id, f.entity_id, f.category, f.status, f.role, f.issue, f.detail, f.source_evidence, f.tier, f.updated, f.ref, f.confidence, f.basis, f.result, e.name AS entity_name, e.type AS entity_type
                          FROM findings f LEFT JOIN entities e ON e.id=f.entity_id WHERE f.id=?""", (fid,))
        if not f:
            raise ValueError("no such finding: " + fid)
        f = f[0]
        f["rests_on"] = _rows(con, """SELECT o.ref, o.issue, o.status, o.confidence, o.basis, o.source_evidence FROM findings o JOIN finding_support s ON s.rests_on=o.id
                                      WHERE s.finding_id=? ORDER BY o.ref""", (fid,))
        findings.append(f)
    evs = list(dict.fromkeys(x for f in findings for src in [f["source_evidence"]] + [c["source_evidence"] for c in f["rests_on"]] for x in EV_RE.findall(src or "")))
    if len(evs) > MAX_EVIDENCE:
        raise ValueError(f"these findings cite {len(evs)} evidence items; choose fewer (at most {MAX_EVIDENCE})")
    evidence, total = [], 0
    for ev in evs:
        r = _rows(con, "SELECT ev_id, title, type, tier, source_location, collected, original_sha256 FROM evidence WHERE ev_id=?", (ev,))
        if not r:
            continue
        r = r[0]
        r["files"] = _rows(con, "SELECT id, path, size_bytes, sha256 FROM evidence_files WHERE ev_id=? AND role='original' ORDER BY path", (ev,))
        r["custody"] = _rows(con, "SELECT at, action, detail FROM evidence_events WHERE ev_id=? ORDER BY at, rowid", (ev,))
        r["text"] = "\n".join(t[0] or "" for t in con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND text_md IS NOT NULL", (ev,)))
        if include_originals:
            total += sum(x["size_bytes"] for x in r["files"])
        evidence.append(r)
    rules = caserules.check(con, entities=[f["entity_id"] for f in findings if f["entity_id"]], evidence=[e["ev_id"] for e in evidence],
                            findings=[f["id"] for f in findings], file_texts={e["ev_id"]: e["text"] for e in evidence} if include_originals else None, signoffs=signoffs)
    for f in findings:
        f["rumor"] = rules["rumor"].get(("finding", f["id"])) or rules["rumor"].get(("entity", f["entity_id"])) or ""
    for i, e in enumerate(evidence, 1):
        e["n"], e["rumor"] = f"E{i}", rules["rumor"].get(("evidence", e["ev_id"]), "")
        e["held"] = include_originals and e["ev_id"] in rules["held_files"]
        if e["held"]:
            total -= sum(x["size_bytes"] for x in e["files"])
    if total > MAX_BYTES:
        raise ValueError(f"the originals add up to {total // 1048576} MB; the limit is {MAX_BYTES // 1048576} MB. Leave the originals out or choose fewer findings")
    return {"findings": findings, "evidence": evidence, "rules": rules, "bytes": total, "include_originals": bool(include_originals)}

def _refs(src, num):
    return ", ".join(num.get(x, x) for x in dict.fromkeys(EV_RE.findall(src or ""))) or "none recorded"

def markdown(sel, title, audience="", intro="", today=None):
    today = today or datetime.date.today().isoformat()
    num = {e["ev_id"]: e["n"] for e in sel["evidence"]}
    out = [f"# {title}", "", f"Prepared {today}" + (f" for {audience}" if audience else "") + ".", ""]
    if intro:
        out += [intro, ""]
    out += ["Each finding lists its sources as evidence references (E1, E2 ...), described in the appendix with where each record came from, when it was "
            "collected, the SHA-256 fingerprint of each original file and its chain of custody. A finding states what the records show; check the original before relying on it.", ""]
    out += ["## Findings", ""]
    for i, f in enumerate(sel["findings"], 1):
        out += [f"### {i}. {f['issue'] or '(untitled finding)'}" + (f" [RUMOR: {f['rumor']}]" if f["rumor"] else ""), ""]
        meta = [x for x in (f"About: {f['entity_name']}" if f["entity_name"] else "", f"Category: {f['category']}" if f["category"] else "",
                            f"Status: {f['status']}" if f["status"] else "", f"Source tier: {f['tier']}" if f["tier"] else "") if x]
        if meta:
            out += [" · ".join(meta), ""]
        if f["detail"]:
            out += [f["detail"], ""]
        out += [f"Sources: {_refs(f['source_evidence'], num)}", ""]
        for c in f["rests_on"]:
            out += [f"- Rests on {c['ref']} ({c['status']}, confidence {c['confidence']}): {c['issue']}" + (f" Basis: {c['basis']}" if c["basis"] else "") + f" Sources: {_refs(c['source_evidence'], num)}"]
        if f["rests_on"]:
            out.append("")
    out += ["## Evidence", ""]
    for e in sel["evidence"]:
        out += [f"### {e['n']}. {e['ev_id']}: {e['title']}" + (f" [RUMOR: {e['rumor']}]" if e["rumor"] else ""), "",
                f"Type {e['type'] or 'n/a'}, source tier {e['tier'] or 'unrated'}. Source: {e['source_location'] or 'not recorded'}. Collected {e['collected'] or 'n/a'}.", ""]
        if e["files"]:
            out += ["| Original file | SHA-256 |", "|---|---|"] + [f"| {Path(x['path']).name} | {x['sha256'] or 'not recorded'} |" for x in e["files"]] + [""]
        if e.get("held"):
            out += ["The original is not included: its text names something this case does not share.", ""]
        if e["custody"]:
            out += ["Chain of custody:", ""] + [f"- {c['at']} {c['action']}" + (f": {c['detail']}" if c["detail"] and c["detail"] != "{}" else "") for c in e["custody"]] + [""]
    if sel["rules"]["signed"]:
        out += ["## Cleared before release", ""] + [f"- {x['target_type']} {x['target_id']}" + (f" ({x['label']})" if x["label"] else "") + f": {x['signoff']}" for x in sel["rules"]["signed"]] + [""]
    return caserules.redact("\n".join(out), sel["rules"]["terms"])[0]

def to_html(md_text, title):
    """A small, safe Markdown-to-HTML for the report's own constructs (headings, paragraphs, lists, tables, bold). Everything is escaped first."""
    out, para, table, items = [], [], [], []
    inline = lambda s: re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(s))
    def flush():
        nonlocal para, table, items
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>"); para = []
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ul>"); items = []
        if table:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table if not re.fullmatch(r"\|?[-| ]+\|?", r.strip())]
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in rows[0]) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:]) + "</tbody></table>"); table = []
    for line in md_text.splitlines():
        m = re.match(r"(#{1,4}) (.*)", line)
        if m:
            flush(); out.append(f"<h{len(m.group(1))}>{inline(m.group(2))}</h{len(m.group(1))}>")
        elif line.startswith("|"):
            if para or items:
                flush()
            table.append(line)
        elif line.startswith("- "):
            if para or table:
                flush()
            items.append(line[2:])
        elif not line.strip():
            flush()
        else:
            if table or items:
                flush()
            para.append(line)
    flush()
    css = ("body{font:11pt/1.45 Georgia,serif;max-width:46em;margin:2em auto;color:#111}h1{font-size:20pt}h2{font-size:15pt;border-bottom:1px solid #999;margin-top:1.6em}"
           "h3{font-size:12pt;margin-top:1.2em}table{border-collapse:collapse;font:9pt monospace;margin:.5em 0}td,th{border:1px solid #bbb;padding:2px 6px;text-align:left;word-break:break-all}"
           "li{margin:.15em 0}@media print{body{margin:0}h2{page-break-after:avoid}h3{page-break-after:avoid}}")
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>{css}</style></head><body>" + "\n".join(out) + "</body></html>"

def chrome():
    for c in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(c)
        if p:
            return p
    return ""

def to_pdf(html_text):
    """The report as PDF bytes, printed by headless Chrome, or b'' when no Chrome is installed or printing fails."""
    exe = chrome()
    if not exe:
        return b""
    d = Path(tempfile.mkdtemp(prefix="prt-packet-"))
    try:
        (d / "r.html").write_text(html_text, encoding="utf-8")
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={d / 'prof'}", f"--print-to-pdf={d / 'r.pdf'}", (d / "r.html").as_uri()],
                       capture_output=True, timeout=120)
        return (d / "r.pdf").read_bytes() if (d / "r.pdf").exists() else b""
    except (OSError, subprocess.TimeoutExpired):
        return b""
    finally:
        shutil.rmtree(d, ignore_errors=True)

def build(con, case_dir, sel, title, audience="", intro="", actor=""):
    """Write the packet under <case>/packets/<id>/ and return its record. Refuses (ValueError) what the case rules stop."""
    why = caserules.refusal(sel["rules"])
    if why:
        raise ValueError(why)
    if not title.strip():
        raise ValueError("give the packet a title")
    case_dir = Path(case_dir); root = case_dir.resolve()
    pid = uuid.uuid4().hex[:12]
    md_text = markdown(sel, title, audience, intro)
    html_text = to_html(md_text, title)
    pdf = to_pdf(html_text)
    buf, manifest, custody = io.BytesIO(), io.StringIO(), io.StringIO()
    mw, cw = csv.writer(manifest), csv.writer(custody)
    mw.writerow(["path_in_packet", "ev_id", "sha256", "size_bytes"]); cw.writerow(["ev_id", "at", "action", "detail"])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("REPORT.md", md_text.encode()), ("REPORT.html", html_text.encode())) + ((("REPORT.pdf", pdf),) if pdf else ()):
            z.writestr(name, data); mw.writerow([name, "", hashlib.sha256(data).hexdigest(), len(data)])
        taken = set()
        for e in sel["evidence"]:
            for c in e["custody"]:
                cw.writerow([e["ev_id"], c["at"], c["action"], c["detail"]])
            if not sel["include_originals"] or e.get("held"):
                continue
            for f in e["files"]:
                p = (case_dir / f["path"]).resolve()
                if root not in p.parents or not p.is_file():
                    continue
                name = f"originals/{e['n']}-{p.name}"
                while name.lower() in taken:
                    name = name.replace(f"originals/{e['n']}-", f"originals/{e['n']}-x", 1)
                taken.add(name.lower())
                z.write(p, name); mw.writerow([name, e["ev_id"], f["sha256"], f["size_bytes"]])
        z.writestr("CUSTODY.csv", custody.getvalue())
        z.writestr("MANIFEST.csv", manifest.getvalue())
    data = buf.getvalue()
    d = case_dir / "packets" / pid
    d.mkdir(parents=True)
    (d / "packet.zip").write_bytes(data)
    (d / "REPORT.md").write_text(md_text, encoding="utf-8")
    (d / "REPORT.html").write_text(html_text, encoding="utf-8")
    if pdf:
        (d / "REPORT.pdf").write_bytes(pdf)
    rec = {"id": pid, "title": title.strip(), "audience": audience, "created": datetime.datetime.now().isoformat(timespec="seconds"), "bytes": len(data),
           "sha256": hashlib.sha256(data).hexdigest(), "findings": [f["id"] for f in sel["findings"]], "evidence": [e["ev_id"] for e in sel["evidence"]],
           "originals": sel["include_originals"], "pdf": bool(pdf), "actor": actor}
    (d / "packet.json").write_text(json.dumps(rec, indent=1))
    from . import ingest
    for e in sel["evidence"]:
        ingest.add_event(con, e["ev_id"], "exported", packet=pid, title=rec["title"], originals=bool(sel["include_originals"] and not e.get("held")))
    caserules.record_signoffs(con, sel["rules"]["signed"], f"packet {pid} ({rec['title']})", actor)
    return rec

def saved(case_dir):
    out = []
    for f in sorted((Path(case_dir) / "packets").glob("*/packet.json")):
        try:
            out.append(json.loads(f.read_text()))
        except ValueError:
            continue
    return sorted(out, key=lambda r: r.get("created", ""), reverse=True)
