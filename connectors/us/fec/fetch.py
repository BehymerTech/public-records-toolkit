#!/usr/bin/env python3
"""OpenFEC connector. stdin: {"mode": candidates|committees|contributions, "query", "min_amount"?, "cycle"?, "max_results"?, "timeout"?, "fixture"?}; stdout: connector JSON.
Key from the FEC_API_KEY environment variable, sent in the X-Api-Key header (never in a URL, so it is not saved with the evidence).
contributions = Schedule A by contributor name; street address and ZIP are removed from the saved record. Standard library only."""
import datetime as dt, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
BASE = "https://api.open.fec.gov/v1"
DROP = ("contributor_street_1", "contributor_street_2", "contributor_zip")

def get_json(url, key, timeout):
    time.sleep(1.0)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA, "X-Api-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        hint = " (the FEC API key was refused or its rate limit is used up)" if e.code in (401, 403, 429) else ""
        raise SystemExit(f"OpenFEC returned HTTP {e.code} for {url}{hint}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise SystemExit(f"could not read {url}: {e}")

def default_cycle(today):
    return today.year + (today.year % 2)

def clean(rec):
    out = {k: v for k, v in rec.items() if k not in DROP}
    cm = out.get("committee")
    if isinstance(cm, dict):                       # the nested committee record carries agent phone numbers and addresses; keep only who and what kind
        out["committee"] = {k: cm.get(k) for k in ("committee_id", "name", "committee_type_full", "party", "state") if k in cm}
    return out

def money(v):
    return f"${v:,.2f}" if isinstance(v, (int, float)) else ""

def main():
    a = json.load(sys.stdin)
    mode = (a.get("mode") or "").strip().lower()
    query = (a.get("query") or "").strip()
    if mode not in ("candidates", "committees", "contributions"):
        raise SystemExit("mode must be candidates, committees or contributions")
    if not query:
        raise SystemExit("a query (name) is required")
    limit = max(1, min(int(a.get("max_results") or 50), 100))
    timeout = float(a.get("timeout") or 60)
    today = dt.date.today()
    if mode == "contributions":
        cycle = int(a.get("cycle") or default_cycle(today))
        qs = {"contributor_name": query, "two_year_transaction_period": cycle, "per_page": limit, "sort": "-contribution_receipt_date"}
        if a.get("min_amount") not in (None, ""):
            qs["min_amount"] = a["min_amount"]
        path = "schedules/schedule_a/"
    else:
        qs = {"q": query, "per_page": limit}
        path = "candidates/search/" if mode == "candidates" else "committees/"
    url = f"{BASE}/{path}?{urllib.parse.urlencode(qs)}"
    if a.get("fixture"):
        data = json.load(open(a["fixture"]))
    else:
        key = os.environ.get("FEC_API_KEY", "").strip()
        if not key:
            raise SystemExit("FEC_API_KEY is not set: enter a free key under Settings, API tokens (https://api.open.fec.gov/developers/)")
        data = get_json(url, key, timeout)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise SystemExit("unexpected response shape from OpenFEC")
    rows = data["results"][:limit]
    total = (data.get("pagination") or {}).get("count", len(rows))
    md = [f"# OpenFEC {mode}: {query}", "", f"Source: {url} (Federal Election Commission). Collected {today.isoformat()}. {total} matching record(s); {len(rows)} kept. Name matches only: confirm before attributing.", ""]
    facts = []
    if mode == "candidates":
        md += ["| Candidate ID | Name | Party | Office | State | Cycles |", "|---|---|---|---|---|---|"]
        md += [f"| {r.get('candidate_id', '')} | {r.get('name', '')} | {r.get('party') or ''} | {r.get('office_full') or r.get('office') or ''} | {r.get('state') or ''} | {', '.join(str(c) for c in (r.get('cycles') or [])[-3:])} |" for r in rows]
        saved = rows
    elif mode == "committees":
        md += ["| Committee ID | Name | Type | Party | State | Treasurer |", "|---|---|---|---|---|---|"]
        md += [f"| {r.get('committee_id', '')} | {r.get('name', '')} | {r.get('committee_type_full') or ''} | {r.get('party') or ''} | {r.get('state') or ''} | {r.get('treasurer_name') or ''} |" for r in rows]
        saved = rows
    else:
        saved = [clean(r) for r in rows]
        md += ["| Date | Contributor | City, State | Amount | Recipient committee | Committee ID | Record |", "|---|---|---|---|---|---|---|"]
        for r in rows:
            cm = r.get("committee") or {}
            cname = r.get("committee_name") or cm.get("name") or ""
            cid = r.get("committee_id") or cm.get("committee_id") or ""
            place = ", ".join(x for x in (r.get("contributor_city"), r.get("contributor_state")) if x)
            md.append(f"| {r.get('contribution_receipt_date') or ''} | {r.get('contributor_name') or ''} | {place} | {money(r.get('contribution_receipt_amount'))} | {cname} | {cid} | {r.get('sub_id') or ''} |")
            amt, who, sub = r.get("contribution_receipt_amount"), " ".join(str(r.get("contributor_name") or "").split()), str(r.get("sub_id") or "").strip()
            if not who or not sub or not isinstance(amt, (int, float)):
                continue
            date = r.get("contribution_receipt_date")
            facts.append({"entity_type": "Person" if r.get("is_individual") else "Business", "name": who, "field": "political_contribution", "value": f"{amt:.2f}",
                          "note": f"to {cname or 'unnamed committee'} ({cid})" + (f"; {place}" if place else "") + (f"; {r['election_type_full']}" if r.get("election_type_full") else ""),
                          "date": date[:10] if re.match(r"\d{4}-\d\d-\d\d", str(date or "")) else None, "record_ref": f"fec:{sub}"})
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:40] or "query"
    print(json.dumps({"evidence": {"title": f"OpenFEC {mode}: {query}"[:150], "type": "records-api", "tier": "T1", "source_location": url, "collected": today.isoformat(),
                                   "content_md": "\n".join(md) + "\n", "originals": [{"filename": f"fec-{mode}-{slug}.json", "text": json.dumps({"pagination": data.get("pagination"), "results": saved}, indent=2, sort_keys=True)}]},
                      "facts": facts}))

if __name__ == "__main__":
    main()
