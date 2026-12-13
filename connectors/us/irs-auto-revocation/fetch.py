#!/usr/bin/env python3
"""IRS Automatic Revocation of Exemption list connector. stdin: {"eins"?, "terms"?, "state"?, "known"?, "fixture"?}; stdout: connector JSON.
Reads https://apps.irs.gov/pub/epostcard/data-download-revocation.zip (one pipe-delimited text file; columns per the IRS data dictionary: TIN | Organization Name |
Sort Name | Address | City | State | Zip Code | Country | Sub Section Code | Revocation Date | Revocation Posting Date | Exemption Reinstatement Date, dates MM/DD/YYYY).
Keeps the rows for the EINs and name fragments asked for, compares them with `known` (what the case holds for each EIN, from the runner) and files only a revocation that is new
to the case or different from it; otherwise {"unchanged": ...}. Standard library only."""
import csv, datetime as dt, hashlib, io, json, pathlib, re, sys, time, urllib.error, urllib.request, zipfile

URL = "https://apps.irs.gov/pub/epostcard/data-download-revocation.zip"
UA = "public-records-toolkit connector us-irs-auto-revocation"
COLS = ("tin", "name", "sort_name", "street", "city", "state", "zip", "country", "subsection", "revoked", "posted", "reinstated")
LABEL = {"irs_revocation_date": "revocation date", "irs_revocation_posted": "revocation posted", "irs_reinstatement_date": "reinstatement date"}

def digits(x):
    return re.sub(r"\D", "", str(x or ""))

def squash(x):
    return re.sub(r"[^A-Z0-9]", "", str(x or "").upper())

def iso(d):
    """The file uses DD-MON-YYYY (15-MAY-2022); the IRS data dictionary says MM/DD/YYYY. Both are read."""
    d = str(d or "").strip()
    for fmt in ("%d-%b-%Y", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(d.title() if "-" in d else d, fmt).date().isoformat()
        except ValueError:
            pass
    return d

def download(cache_dir=None):
    """(zip bytes, last-modified, note). With a cache folder the IRS's ETag / Last-Modified are sent back (If-None-Match, If-Modified-Since): 'not modified' reuses the
    saved copy, whose SHA-256 is checked against the one recorded when it was downloaded; a newer file replaces it. The IRS publishes no hash of its own."""
    time.sleep(1.0)
    cache = pathlib.Path(cache_dir) if cache_dir else None
    zf, mf = (cache / "revocation.zip", cache / "revocation.json") if cache else (None, None)
    meta = {}
    if cache and zf.exists() and mf.exists():
        try:
            meta = json.loads(mf.read_text())
            if hashlib.sha256(zf.read_bytes()).hexdigest() != meta.get("sha256"):
                meta = {}                                          # the saved copy is damaged: fetch again
        except (ValueError, OSError):
            meta = {}
    head = {"User-Agent": UA}
    if meta.get("etag"):
        head["If-None-Match"] = meta["etag"]
    if meta.get("last_modified"):
        head["If-Modified-Since"] = meta["last_modified"]
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers=head), timeout=600) as r:
            raw, etag, mod = r.read(), r.headers.get("ETag", ""), r.headers.get("Last-Modified", "")
    except urllib.error.HTTPError as e:
        if e.code == 304 and meta:
            return zf.read_bytes(), meta.get("last_modified", ""), f"unchanged since {meta.get('downloaded', '')[:10]} (ETag matched); saved copy reused, SHA-256 {meta['sha256']}"
        raise SystemExit(f"the IRS answered HTTP {e.code} for the revocation list")
    sha = hashlib.sha256(raw).hexdigest()
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
        zf.write_bytes(raw)
        mf.write_text(json.dumps({"etag": etag, "last_modified": mod, "sha256": sha, "length": len(raw), "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}))
    return raw, mod, f"downloaded {len(raw):,} bytes, SHA-256 {sha}"

def rows_of(raw):
    """The data rows of the file, as dicts, from the zip (or from plain text when a fixture is not zipped)."""
    if raw[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(raw))
        raw = z.read(next(n for n in z.namelist() if not n.endswith("/")))
    text = raw.decode("latin-1")
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < len(COLS) or not digits(parts[0]) or len(digits(parts[0])) != 9:
            continue                                                  # a header or a stray line
        yield dict(zip(COLS, parts))

def normalize(r):
    return {"ein": digits(r["tin"]), "name": " ".join(r["name"].split()), "sort_name": r["sort_name"], "subsection": r["subsection"].zfill(2) if r["subsection"] else "",
            "address": ", ".join(x for x in (r["street"], r["city"], (r["state"] + " " + r["zip"]).strip()) if x),
            "irs_revocation_date": iso(r["revoked"]), "irs_revocation_posted": iso(r["posted"]), "irs_reinstatement_date": iso(r["reinstated"])}

def differences(n, known):
    rec = known.get(n["ein"])
    if rec is None or not any(rec.get(f) for f in LABEL):          # the case holds nothing about a revocation for this EIN yet
        return None
    out = []
    for f, label in LABEL.items():
        have = [iso(v) for v in rec.get(f) or []]                  # (an earlier run kept the file's own DD-MON-YYYY form)
        if n[f] and n[f] not in have:
            out.append((label, "; ".join(have) or "not recorded", n[f]))
    return out

def build(raw, modified, eins, terms, state, known, note=""):
    rows = list(rows_of(raw))
    wantq = [squash(t) for t in terms if len(squash(t)) >= 5]
    hits = {}
    for r in rows:
        e = digits(r["tin"])
        if state and r["state"].upper() != state:
            by_name = False
        else:
            by_name = any(t in squash(r["name"] + r["sort_name"]) for t in wantq)
        if e in eins or by_name:
            hits.setdefault(e, r)
    today = dt.date.today().isoformat()
    looked = ", ".join([f"EIN {e[:2]}-{e[2:]}" for e in sorted(eins)] + [f"name '{t}'" for t in terms])
    new, changed = [], []
    for e, r in hits.items():
        n = normalize(r)
        d = differences(n, known)
        (new if d is None else changed if d else []).append((n, d))
    if not (new or changed):
        return {"unchanged": f"checked {today} (IRS list, {len(rows):,} organizations, updated {modified or 'date not reported'}; {note or 'as supplied'}): looked for {looked}. " + (f"{len(hits)} on the list, all already recorded." if hits else "None of them is on the auto-revocation list.")}
    md = [f"# IRS automatic revocation list: {len(new)} new, {len(changed)} changed", "", f"Source: {URL} (public IRS file, {len(rows):,} organizations, server last modified {modified or 'not reported'}). Collected {today}. File: {note or 'as supplied'}. Looked for: {looked}.", ""]
    facts = []
    for label, group in (("Revoked, new to the case", new), ("Different from the case", changed)):
        for n, d in group:
            reinst = f"; reinstated {n['irs_reinstatement_date']}" if n["irs_reinstatement_date"] else "; no reinstatement on the list"
            md += [f"## {label}: {n['name']} (EIN {n['ein'][:2]}-{n['ein'][2:]})", f"- Exemption revoked effective {n['irs_revocation_date']} (posted to the list {n['irs_revocation_posted'] or 'date not given'}){reinst}.",
                   f"- {n['address']}; subsection {n['subsection'] or 'not given'}."]
            md += [f"- {w}: was {was}, now {now}" for w, was, now in (d or [])]
            md.append("")
            for f in ("ein", "irs_revocation_date", "irs_revocation_posted", "irs_reinstatement_date", "irs_subsection", "address"):
                v = n["ein"] if f == "ein" else n["subsection"] if f == "irs_subsection" else n[f]
                if v:
                    facts.append({"entity_type": "Business", "name": n["name"], "field": f, "value": v, "record_ref": f"ein:{n['ein']}", "match": {"field": "ein", "value": n["ein"]},
                                  "note": "IRS automatic revocation list: exemption removed for not filing a return or notice three years running" if f == "irs_revocation_date" else ""})
    keep = [dict(zip(COLS, [hits[n["ein"]][c] for c in COLS])) for n, _ in new + changed]
    out = io.StringIO(); w = csv.DictWriter(out, fieldnames=list(COLS)); w.writeheader(); w.writerows(keep)
    return {"evidence": {"title": f"IRS auto-revocation list: {', '.join([n['name'] for n, _ in new + changed])}"[:150], "type": "records-api", "tier": "T1", "source_location": URL, "collected": today,
                         "content_md": "\n".join(md), "originals": [{"filename": f"auto-revocation-matches-{today}.csv", "text": out.getvalue()}]}, "facts": facts}

def main():
    a = json.load(sys.stdin)
    eins = {digits(e) for e in re.split(r"[,\s]+", str(a.get("eins") or "")) if digits(e)}
    terms = [t.strip() for t in re.split(r"[,\n]", str(a.get("terms") or "")) if t.strip()]
    if not eins and not terms:
        raise SystemExit("give at least one EIN or name to look for")
    if any(len(e) != 9 for e in eins):
        raise SystemExit("each EIN needs 9 digits")
    state = re.sub(r"[^A-Za-z]", "", str(a.get("state") or "")).upper()[:2]
    raw, modified, note = (open(a["fixture"], "rb").read(), "", "") if a.get("fixture") else download(a.get("cache_dir"))
    known = {digits(k): v for k, v in (a.get("known") or {}).items()}
    print(json.dumps(build(raw, modified, eins, terms, state, known, note)))

if __name__ == "__main__":
    main()
