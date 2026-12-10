#!/usr/bin/env python3
"""ProPublica Nonprofit Explorer connector. stdin: {"mode": "search"|"organization", "query"?, "state"?, "ein"?, "timeout"?, "fixture"?}; stdout: connector JSON.
search: /api/v2/search.json (name matches only, no facts). organization: /api/v2/organizations/<EIN>.json (organization record plus filings),
saved as the original JSON plus a content.md summary, with one Business entity and revenue/expenses/assets facts per filing year. Standard library only."""
import calendar, datetime as dt, json, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
BASE = "https://projects.propublica.org/nonprofits/api/v2"

def get_json(url, timeout):
    time.sleep(1.0)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"ProPublica Nonprofit Explorer returned HTTP {e.code} for {url}" + (" (no such EIN)" if e.code == 404 else ""))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise SystemExit(f"could not read {url}: {e}")

def money(v):
    return f"${v:,.0f}" if isinstance(v, (int, float)) else ""

def period_end(f):
    """Last day of the filing's tax period (tax_prd is YYYYMM) as an ISO date; the year alone if that is all there is."""
    p = str(f.get("tax_prd") or "")
    if re.fullmatch(r"\d{6}", p):
        y, m = int(p[:4]), int(p[4:])
        if 1 <= m <= 12:
            return dt.date(y, m, calendar.monthrange(y, m)[1]).isoformat()
    return f"{f['tax_prd_yr']}-12-31" if f.get("tax_prd_yr") else None

def fmt_ein(v):
    s = re.sub(r"\D", "", str(v)).zfill(9)
    return f"{s[:2]}-{s[2:]}"

def search_doc(a, data, url, today):
    orgs = data.get("organizations") or []
    md = [f"# ProPublica Nonprofit Explorer search: {a['query']}" + (f" ({a['state'].upper()})" if a.get("state") else ""), "",
          f"Source: {url}. Collected {today}. {data.get('total_results', len(orgs))} result(s); {len(orgs)} on this page. Name matches only: confirm with a second identifier before attributing.", "",
          "| EIN | Name | City | State | NTEE |", "|---|---|---|---|---|"]
    md += [f"| {o.get('strein') or fmt_ein(o.get('ein', ''))} | {o.get('name', '')} | {o.get('city', '')} | {o.get('state', '')} | {o.get('ntee_code') or ''} |" for o in orgs]
    slug = re.sub(r"[^a-z0-9]+", "-", a["query"].lower()).strip("-")[:40] or "search"
    return {"evidence": {"title": f"ProPublica nonprofit search: {a['query']}"[:150], "type": "records-api", "tier": "T1", "source_location": url, "collected": today,
                         "content_md": "\n".join(md) + "\n", "originals": [{"filename": f"propublica-search-{slug}.json", "text": json.dumps(data, indent=2, sort_keys=True)}]}, "facts": []}

def org_doc(data, url, today):
    o = data.get("organization") or {}
    name = " ".join(str(o.get("name") or "").split())
    if not name:
        raise SystemExit("unexpected response shape from ProPublica (no organization name)")
    ein = fmt_ein(o.get("ein", ""))
    filings = sorted(data.get("filings_with_data") or [], key=lambda f: f.get("tax_prd") or 0, reverse=True)
    other = sorted(data.get("filings_without_data") or [], key=lambda f: f.get("tax_prd") or 0, reverse=True)
    ref = f"ein:{ein}"
    facts = []
    def add(field, value, note="", date=None, rref=ref):
        if str(value).strip():
            facts.append({"entity_type": "Business", "name": name, "field": field, "value": str(value).strip(), "note": note, "date": date, "record_ref": rref})
    add("ein", ein, "IRS employer identification number")
    add("ntee_code", o.get("ntee_code") or "", "National Taxonomy of Exempt Entities classification")
    addr = ", ".join(x for x in (str(o.get("address") or "").strip(), str(o.get("city") or "").strip(), (str(o.get("state") or "") + " " + str(o.get("zipcode") or "")).strip()) if x)
    add("address", addr, "address on the IRS master file")
    md = [f"# {name} (EIN {ein})", "", f"Source: {url}. Collected {today}. ProPublica Nonprofit Explorer, from IRS data.", "",
          f"- Address: {addr}" + (f" (care of {o['careofname']})" if o.get("careofname") else ""), f"- NTEE: {o.get('ntee_code') or 'n/a'}; subsection: {o.get('subsection_code', 'n/a')}; ruling date: {o.get('ruling_date') or 'n/a'}",
          f"- Master file totals: assets {money(o.get('asset_amount'))}, income {money(o.get('income_amount'))}, revenue {money(o.get('revenue_amount'))}", "",
          "## Filings with data", "", "| Fiscal year | Period | Revenue | Expenses | Assets | Officer compensation | PDF |", "|---|---|---|---|---|---|---|"]
    for f in filings:
        year, date = f.get("tax_prd_yr"), period_end(f)
        rref = f"{ref}:fy{year}"
        for field, key in (("revenue", "totrevenue"), ("expenses", "totfuncexpns"), ("assets", "totassetsend")):
            if isinstance(f.get(key), (int, float)):
                add(field, f[key], f"Form 990 filing for fiscal year {year}", date, rref)
        if isinstance(f.get("compnsatncurrofcr"), (int, float)) and f["compnsatncurrofcr"]:
            add("officer_compensation", f["compnsatncurrofcr"], f"compensation of current officers, fiscal year {year}", date, rref)
        md.append(f"| {year} | {f.get('tax_prd', '')} | {money(f.get('totrevenue'))} | {money(f.get('totfuncexpns'))} | {money(f.get('totassetsend'))} | "
                  f"{money(f.get('compnsatncurrofcr'))} | {f.get('pdf_url') or ''} |")
    if other:
        md += ["", "## Filings without extracted data (PDF links only)", ""] + [f"- {f.get('tax_prd_yr')} {f.get('formtype_str', '')}: {f.get('pdf_url') or 'no PDF'}" for f in other]
    return {"evidence": {"title": f"ProPublica Nonprofit Explorer: {name} ({ein})"[:150], "type": "records-api", "tier": "T1", "source_location": url, "collected": today,
                         "content_md": "\n".join(md) + "\n", "originals": [{"filename": f"propublica-{re.sub(r'-', '', ein)}.json", "text": json.dumps(data, indent=2, sort_keys=True)}]}, "facts": facts}

def main():
    a = json.load(sys.stdin)
    mode = (a.get("mode") or "search").strip().lower()
    timeout = float(a.get("timeout") or 60)
    today = dt.date.today().isoformat()
    if mode == "search":
        a["query"] = (a.get("query") or "").strip()
        if not a["query"]:
            raise SystemExit("search mode needs a query")
        qs = {"q": a["query"]}
        if (a.get("state") or "").strip():
            qs["state[id]"] = a["state"].strip().upper()
        url = f"{BASE}/search.json?{urllib.parse.urlencode(qs)}"
        data = json.load(open(a["fixture"])) if a.get("fixture") else get_json(url, timeout)
        if not isinstance(data, dict):
            raise SystemExit("unexpected response shape from ProPublica")
        doc = search_doc(a, data, url, today)
    elif mode == "organization":
        digits = re.sub(r"\D", "", str(a.get("ein") or ""))
        if len(digits) != 9:
            raise SystemExit("organization mode needs a 9-digit EIN")
        url = f"{BASE}/organizations/{digits}.json"
        data = json.load(open(a["fixture"])) if a.get("fixture") else get_json(url, timeout)
        if not isinstance(data, dict):
            raise SystemExit("unexpected response shape from ProPublica")
        doc = org_doc(data, url, today)
    else:
        raise SystemExit("mode must be search or organization")
    print(json.dumps(doc))

if __name__ == "__main__":
    main()
