#!/usr/bin/env python3
"""SEC EDGAR connector. stdin: {"company"? | "cik"?, "forms"?, "max_filings"?, "user_agent"?, "timeout"?, "fixture"?}; stdout: connector JSON.
Name -> CIK via https://www.sec.gov/files/company_tickers.json; then https://data.sec.gov/submissions/CIK##########.json for the recent filings
(form, filing date, accession number, link). Saves the raw submissions JSON as the original. Standard library only."""
import datetime as dt, json, re, sys, time, urllib.error, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"

def get_json(url, ua, timeout):
    time.sleep(1.0)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        hint = " (the SEC blocks clients it does not accept as identified; pass a user_agent that includes your organisation's contact details)" if e.code == 403 else ""
        raise SystemExit(f"SEC returned HTTP {e.code} for {url}{hint}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise SystemExit(f"could not read {url}: {e}")

def norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()

def find_companies(tickers, name):
    want = norm(name)
    rows = [{"cik": str(v["cik_str"]).zfill(10), "title": v.get("title", ""), "ticker": v.get("ticker", "")} for v in (tickers.values() if isinstance(tickers, dict) else tickers)]
    exact = [r for r in rows if norm(r["title"]) == want]
    if exact:
        return exact[:1], rows
    seen, hits = set(), []
    for r in rows:
        if want and want in norm(r["title"]) and r["cik"] not in seen:
            seen.add(r["cik"]); hits.append(r)
    return hits, rows

def evidence(title, url, today, md, originals, facts):
    return {"evidence": {"title": title[:150], "type": "records-api", "tier": "T1", "source_location": url, "collected": today, "content_md": "\n".join(md) + "\n", "originals": originals}, "facts": facts}

def main():
    a = json.load(sys.stdin)
    ua = (a.get("user_agent") or "").strip() or UA
    timeout = float(a.get("timeout") or 60)
    limit = max(1, min(int(a.get("max_filings") or 40), 200))
    keep = {f.strip().upper() for f in re.split(r"[,\n]", str(a.get("forms") or "")) if f.strip()}
    fx = json.load(open(a["fixture"])) if a.get("fixture") else None
    today = dt.date.today().isoformat()
    cik = re.sub(r"\D", "", str(a.get("cik") or ""))
    company = (a.get("company") or "").strip()
    if not cik and not company:
        raise SystemExit("give a company name or a cik")
    if not cik:
        turl = "https://www.sec.gov/files/company_tickers.json"
        tickers = fx["company_tickers"] if fx else get_json(turl, ua, timeout)
        hits, _ = find_companies(tickers, company)
        if not hits:
            raise SystemExit(f"no listed company matches {company!r}; try a shorter name, or pass the cik for a company that is not listed")
        if len(hits) > 1:
            md = [f"# SEC EDGAR: candidates for {company!r}", "", f"Source: {turl}. Collected {today}. {len(hits)} listed companies match; re-run with a cik to choose one.", "", "| CIK | Company | Ticker |", "|---|---|---|"]
            md += [f"| {h['cik']} | {h['title']} | {h['ticker']} |" for h in hits[:50]]
            print(json.dumps(evidence(f"SEC EDGAR candidates: {company}", turl, today, md, [{"filename": "edgar-candidates.json", "text": json.dumps(hits[:50], indent=2)}], [])))
            return
        cik = hits[0]["cik"]
    cik = cik.zfill(10)
    if len(cik) != 10:
        raise SystemExit("a CIK has at most 10 digits")
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    data = fx["submissions"] if fx else get_json(url, ua, timeout)
    rec = ((data or {}).get("filings") or {}).get("recent") if isinstance(data, dict) else None
    if not isinstance(rec, dict) or not data.get("name"):
        raise SystemExit("unexpected response shape from the SEC submissions API")
    name = " ".join(str(data["name"]).split())
    n = len(rec.get("accessionNumber") or [])
    col = lambda k, i: (rec.get(k) or [""] * n)[i] if i < len(rec.get(k) or []) else ""
    filings = []
    for i in range(n):
        form = col("form", i)
        if keep and form.upper() not in keep:
            continue
        acc = col("accessionNumber", i)
        doc = col("primaryDocument", i)
        link = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}" if doc else f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
        filings.append({"form": form, "date": col("filingDate", i), "report_date": col("reportDate", i), "accession": acc, "desc": col("primaryDocDescription", i), "link": link})
        if len(filings) >= limit:
            break
    ref = f"cik:{cik}"
    facts = [{"entity_type": "Business", "name": name, "field": "cik", "value": cik, "note": "SEC Central Index Key", "record_ref": ref}]
    if data.get("sic"):
        facts.append({"entity_type": "Business", "name": name, "field": "sic_code", "value": str(data["sic"]), "note": data.get("sicDescription", ""), "record_ref": ref})
    for f in filings:
        facts.append({"entity_type": "Business", "name": name, "field": "sec_filing", "value": f"{f['form']} {f['accession']}", "note": f["desc"] or f["link"],
                      "date": f["date"] if re.fullmatch(r"\d{4}-\d\d-\d\d", f["date"] or "") else None, "record_ref": f"sec:{f['accession']}"})
    md = [f"# SEC EDGAR: {name} (CIK {cik})", "", f"Source: {url}. Collected {today}.", "",
          f"- Tickers: {', '.join(data.get('tickers') or []) or 'none'}; exchanges: {', '.join(x for x in data.get('exchanges') or [] if x) or 'none'}",
          f"- SIC: {data.get('sic', 'n/a')} {data.get('sicDescription', '')}; entity type: {data.get('entityType', 'n/a')}; state of incorporation: {data.get('stateOfIncorporation') or 'n/a'}", "",
          f"## Recent filings ({len(filings)}" + (f", forms {', '.join(sorted(keep))}" if keep else "") + ")", "", "| Form | Filed | Period | Accession | Link |", "|---|---|---|---|---|"]
    md += [f"| {f['form']} | {f['date']} | {f['report_date']} | {f['accession']} | {f['link']} |" for f in filings]
    print(json.dumps(evidence(f"SEC EDGAR filings: {name} (CIK {cik})", url, today, md, [{"filename": f"edgar-submissions-CIK{cik}.json", "text": json.dumps(data, indent=2, sort_keys=True)}], facts)))

if __name__ == "__main__":
    main()
