#!/usr/bin/env python3
"""IRS Exempt Organizations Business Master File connector. stdin: {"state": "oh", "terms": "a, b", "fixture"?}; stdout: connector JSON.
Reads the state's public CSV and keeps the rows whose NAME, ICO (care of) or SORT_NAME contain any term (case-insensitive), the same
rule the case collection used. Saves the matching rows as a CSV original (header kept) plus the source file's date, size and SHA-256, and
records one Business entity per match with its EIN, address, classification and the reported dollar amounts. Standard library only."""
import csv, datetime as dt, hashlib, io, json, re, sys, time, urllib.request

UA = "public-records-toolkit connector us-irs-eo-bmf"
FIELDS = [("EIN", "ein"), ("ICO", "care_of"), ("NTEE_CD", "ntee_code"), ("RULING", "irs_ruling_year"), ("STATUS", "irs_status"), ("SUBSECTION", "irs_subsection"),
          ("ASSET_AMT", "irs_asset_amount"), ("INCOME_AMT", "irs_income_amount"), ("REVENUE_AMT", "irs_revenue_amount")]
STATUS = {"01": "unconditional exemption", "02": "conditional exemption", "12": "trust described in section 4947(a)(2)", "25": "organization terminating its exempt status"}

def download(state):
    time.sleep(1.0)
    req = urllib.request.Request(f"https://www.irs.gov/pub/irs-soi/eo_{state}.csv", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read(), r.headers.get("Last-Modified", ""), r.geturl()

def collect(a):
    state = re.sub(r"[^a-z]", "", str(a.get("state", "")).lower())
    if len(state) != 2:
        raise SystemExit("state must be a two-letter code")
    if a.get("fixture"):
        return open(a["fixture"], "rb").read(), "", f"https://www.irs.gov/pub/irs-soi/eo_{state}.csv", state
    raw, modified, url = download(state)
    return raw, modified, url, state

def build(raw, modified, url, state, terms):
    text = raw.decode("utf-8", "replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    want = [t.strip().upper() for t in terms if t.strip()]
    squash = lambda x: re.sub(r"[^A-Z0-9]", "", x.upper())          # "Harbor Note Club" also finds HARBORNOTE CLUB and HARBOR-NOTE CLUB
    wantq = [squash(t) for t in want if len(squash(t)) >= 6]
    def hit(r):
        text = " ".join((r.get("NAME", ""), r.get("ICO", ""), r.get("SORT_NAME", "")))
        return any(t in text.upper() for t in want) or any(t in squash(text) for t in wantq)
    hits = [r for r in rows if hit(r)]
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(rows[0].keys()) if rows else [])
    w.writeheader(); w.writerows(hits)
    today = dt.date.today().isoformat()
    sha = hashlib.sha256(raw).hexdigest()
    facts = []
    for r in hits:
        name = " ".join(r["NAME"].split())
        def add(field, value, note=""):
            if str(value).strip():
                facts.append({"entity_type": "Business", "name": name, "field": field, "value": str(value).strip(), "note": note, "record_ref": f"ein:{r['EIN']}"})
        for col, field in FIELDS:
            note = ""
            if col == "STATUS":
                note = f"IRS code {r.get('STATUS', '')}" + (f": {STATUS[r['STATUS']]}" if r.get("STATUS") in STATUS else "")
            add(field, r.get(col, ""), note)
        add("address", ", ".join(x for x in (r.get("STREET", "").strip(), r.get("CITY", "").strip(), (r.get("STATE", "").strip() + " " + r.get("ZIP", "").strip()).strip()) if x))
    md = [f"# IRS Exempt Organizations Business Master File: {state.upper()}", "",
          f"Source: {url} (public IRS file). Collected {today}. Server last modified: {modified or 'not reported'}. File: {len(raw):,} bytes, {len(rows):,} organizations, SHA-256 {sha}.", "",
          f"Searched NAME, care-of and sort name for: {', '.join(terms)}. {len(hits)} match(es).", "", "| EIN | Name | City | NTEE | Ruling | Assets | Income |", "|---|---|---|---|---|---|---|"]
    md += [f"| {r['EIN']} | {r['NAME']} | {r['CITY']} | {r.get('NTEE_CD', '')} | {r.get('RULING', '')} | {r.get('ASSET_AMT', '')} | {r.get('INCOME_AMT', '')} |" for r in hits]
    return {"evidence": {"title": f"IRS EO BMF {state.upper()}: {', '.join(terms)}"[:150], "type": "records-api", "tier": "T1", "source_location": url, "collected": today, "content_md": "\n".join(md) + "\n",
                         "originals": [{"filename": f"eo_{state}-matches-{today}.csv", "text": out.getvalue()}]}, "facts": facts}

def main():
    a = json.load(sys.stdin)
    terms = [t.strip() for t in re.split(r"[,\n]", str(a.get("terms", ""))) if t.strip()]
    if not terms:
        raise SystemExit("give at least one term to look for")
    raw, modified, url, state = collect(a)
    print(json.dumps(build(raw, modified, url, state, terms)))

if __name__ == "__main__":
    main()
