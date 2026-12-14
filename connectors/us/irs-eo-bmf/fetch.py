#!/usr/bin/env python3
"""IRS Exempt Organizations Business Master File connector. stdin: {"state": "oh", "terms": "a, b", "fixture"?}; stdout: connector JSON.
Reads the state's public CSV and keeps the rows whose NAME, ICO (care of) or SORT_NAME contain any term (case-insensitive), the same
rule the case collection used. Saves every matching row as a CSV original (header kept) plus the source file's date, size and SHA-256.
A matching row becomes a Business entity (EIN, address, classification, reported dollar amounts) only when it is plainly the organization
asked for: its own name is the term, give or take "The" and trailing words like Inc, Foundation or Club, and it is in `near` when that is
given (cities or ZIP prefixes); or its EIN is listed in `eins`. A word like "st peter" otherwise matches dozens of unrelated organizations
across the state, and each would become a record and a Triage task. `record_all: true` restores recording every hit. The evidence says,
row by row, whether it was recorded and why. Standard library only."""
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

GENERIC = {"THE", "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LLC", "LTD", "LIMITED", "FOUNDATION", "FUND", "ASSOCIATION", "ASSN",
           "CLUB", "BOOSTERS", "BOOSTER", "SOCIETY", "ORGANIZATION", "ORG", "NFP", "NONPROFIT"}

def core(name):
    """A name without punctuation, a leading "The" and trailing generic words: "The Harbor Note Club, Inc." -> HARBORNOTE."""
    toks = re.findall(r"[A-Z0-9]+", str(name).upper().replace("&", " AND "))
    if toks and toks[0] == "THE":
        toks = toks[1:]
    while toks and toks[-1] in GENERIC:
        toks.pop()
    return "".join(toks)

def is_close(name, term):
    c = core(term)
    return bool(c) and core(name) == c

def places(near):
    """`near`: cities and ZIP prefixes, comma-separated ("Riverton, Lakeside, 454")."""
    items = [x.strip().upper() for x in re.split(r"[,\n;]", str(near or "")) if x.strip()]
    return {x for x in items if not x.isdigit()}, tuple(x for x in items if x.isdigit())

def decide(r, terms, eins, near, record_all):
    """(recorded?, why) for one matching row."""
    if r.get("EIN", "") in eins:
        return True, "EIN asked for"
    if record_all:
        return True, "every match recorded (record_all)"
    names = [r.get("NAME", ""), r.get("SORT_NAME", "")]
    term = next((t for t in terms for n in names if n and is_close(n, t)), None)
    if not term:
        return False, "not recorded: the name only partly matches (or only the care-of line does)"
    cities, zips = near
    if (cities or zips) and r.get("CITY", "").strip().upper() not in cities and not r.get("ZIP", "").strip().startswith(zips or ("\0",)):
        return False, f"not recorded: same name as \"{term}\" but in {r.get('CITY', '').strip() or 'an unlisted city'}, outside the places given"
    return True, f"name is \"{term}\"" + (" in a place given" if cities or zips else "")

def build(raw, modified, url, state, terms, eins=(), near="", record_all=False):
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
    facts, why = [], {}
    eins = {re.sub(r"\D", "", e) for e in eins}
    near = places(near)
    for r in hits:
        ok, why[r["EIN"]] = decide(r, terms, eins, near, record_all)
        if not ok:
            continue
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
          f"Searched NAME, care-of and sort name for: {', '.join(terms)}. {len(hits)} match(es); {sum(why[r['EIN']].startswith(('name', 'EIN', 'every')) for r in hits)} recorded as a business in the case."
          + (f" Places: {', '.join(sorted(near[0]) + list(near[1]))}." if near[0] or near[1] else "") + (f" EINs asked for: {', '.join(sorted(eins))}." if eins else ""), "",
          "A match is recorded only when its own name is a term (or its EIN was asked for); the rest are listed here for reference. To add one, run again with its EIN in `eins`.", "",
          "| EIN | Name | City | NTEE | Ruling | Assets | Income | Recorded |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {r['EIN']} | {r['NAME']} | {r['CITY']} | {r.get('NTEE_CD', '')} | {r.get('RULING', '')} | {r.get('ASSET_AMT', '')} | {r.get('INCOME_AMT', '')} | {why[r['EIN']]} |" for r in hits]
    return {"evidence": {"title": f"IRS EO BMF {state.upper()}: {', '.join(terms)}"[:150], "type": "records-api", "tier": "T1", "source_location": url, "collected": today, "content_md": "\n".join(md) + "\n",
                         "originals": [{"filename": f"eo_{state}-matches-{today}.csv", "text": out.getvalue()}]}, "facts": facts}

def main():
    a = json.load(sys.stdin)
    terms = [t.strip() for t in re.split(r"[,\n]", str(a.get("terms", ""))) if t.strip()]
    if not terms:
        raise SystemExit("give at least one term to look for")
    eins = [e for e in re.split(r"[,\s]+", str(a.get("eins") or "")) if re.sub(r"\D", "", e)]
    record_all = str(a.get("record_all", "")).lower() in ("true", "1", "yes")
    raw, modified, url, state = collect(a)
    print(json.dumps(build(raw, modified, url, state, terms, eins, a.get("near", ""), record_all)))

if __name__ == "__main__":
    main()
