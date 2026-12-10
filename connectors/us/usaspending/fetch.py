#!/usr/bin/env python3
"""USAspending.gov connector. stdin: {"recipient", "years"?, "award_type"?: contracts|grants|all, "max_results"?, "timeout"?, "fixture"?}; stdout: connector JSON.
Calls POST /api/v2/search/spending_by_award/ (contracts and grants cannot share one request, so "all" makes one request per group).
Saves the raw responses as the original and a table as content.md; records one federal_award fact per award. Standard library only."""
import datetime as dt, json, re, sys, time, urllib.error, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
GROUPS = {"contracts": ["A", "B", "C", "D"], "grants": ["02", "03", "04", "05"]}
FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Awarding Agency", "Awarding Sub Agency", "Start Date", "End Date", "Award Type", "Description", "generated_internal_id"]

def post(body, timeout):
    time.sleep(1.0)
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200] if hasattr(e, "read") else ""
        raise SystemExit(f"USAspending returned HTTP {e.code}: {detail}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise SystemExit(f"could not read USAspending: {e}")

def fiscal_window(years, today):
    fy = today.year + (1 if today.month >= 10 else 0)
    return f"{fy - years}-10-01", f"{fy}-09-30"

def collect(kind, recipient, window, limit, timeout):
    results, page = [], 1
    while len(results) < limit:
        body = {"filters": {"recipient_search_text": [recipient], "award_type_codes": GROUPS[kind], "time_period": [{"start_date": window[0], "end_date": window[1]}]},
                "fields": FIELDS, "sort": "Award Amount", "order": "desc", "limit": min(100, limit), "page": page}
        resp = post(body, timeout)
        if not isinstance(resp, dict) or not isinstance(resp.get("results"), list):
            raise SystemExit("unexpected response shape from USAspending")
        results += resp["results"]
        if not (resp.get("page_metadata") or {}).get("hasNext"):
            break
        page += 1
    return {"results": results[:limit], "page_metadata": {"truncated": len(results) > limit}}

def main():
    a = json.load(sys.stdin)
    recipient = (a.get("recipient") or "").strip()
    if not recipient:
        raise SystemExit("a recipient name is required")
    kind = (a.get("award_type") or "all").strip().lower()
    if kind not in ("contracts", "grants", "all"):
        raise SystemExit("award_type must be contracts, grants or all")
    years = max(1, min(int(a.get("years") or 3), 10))
    limit = max(1, min(int(a.get("max_results") or 50), 200))
    timeout = float(a.get("timeout") or 60)
    today = dt.date.today()
    window = fiscal_window(years, today)
    kinds = ["contracts", "grants"] if kind == "all" else [kind]
    if a.get("fixture"):
        fx = json.load(open(a["fixture"]))
        raw = {k: fx.get(k) or {"results": []} for k in kinds}
    else:
        raw = {k: collect(k, recipient, window, limit, timeout) for k in kinds}
    facts, md = [], [f"# USAspending awards: {recipient}", "",
                     f"Source: {URL} (U.S. Treasury, public data). Collected {today.isoformat()}. Window: {window[0]} to {window[1]} ({years} federal fiscal year(s)). Text match on recipient name: confirm the recipient before relying on a row.", ""]
    for k in kinds:
        rows = raw[k].get("results") or []
        md += [f"## {k.capitalize()} ({len(rows)})", "", "| Award ID | Recipient | Amount | Agency | Start | End | Description |", "|---|---|---|---|---|---|---|"]
        for r in rows:
            amt = r.get("Award Amount")
            md.append(f"| {r.get('Award ID', '')} | {r.get('Recipient Name', '')} | {'${:,.2f}'.format(amt) if isinstance(amt, (int, float)) else ''} | {r.get('Awarding Agency') or ''} | {r.get('Start Date') or ''} | {r.get('End Date') or ''} | "
                      f"{' '.join(str(r.get('Description') or '').split())[:80].replace('|', '/')} |")
            name, award = " ".join(str(r.get("Recipient Name") or "").split()), str(r.get("Award ID") or "").strip()
            if not name or not award or not isinstance(amt, (int, float)):
                continue
            agency = " / ".join(x for x in (r.get("Awarding Agency"), r.get("Awarding Sub Agency")) if x)
            period = f"{r.get('Start Date') or '?'} to {r.get('End Date') or '?'}"
            desc = " ".join(str(r.get("Description") or "").split())[:120]
            facts.append({"entity_type": "Business", "name": name, "field": "federal_award", "value": f"{amt:.2f}",
                          "note": f"{k[:-1]} award {award}; {agency or 'agency not stated'}; period {period}" + (f"; {desc}" if desc else ""),
                          "date": r.get("Start Date") if re.fullmatch(r"\d{4}-\d\d-\d\d", str(r.get("Start Date") or "")) else None, "record_ref": f"usaspending:{r.get('generated_internal_id') or award}"})
        md.append("")
        if raw[k].get("page_metadata", {}).get("truncated"):
            md += [f"More {k} exist than the {limit} kept; raise max_results or narrow the name.", ""]
    slug = re.sub(r"[^a-z0-9]+", "-", recipient.lower()).strip("-")[:40] or "recipient"
    print(json.dumps({"evidence": {"title": f"USAspending awards: {recipient}"[:150], "type": "records-api", "tier": "T1", "source_location": URL, "collected": today.isoformat(),
                                   "content_md": "\n".join(md) + "\n", "originals": [{"filename": f"usaspending-{slug}.json", "text": json.dumps({"recipient": recipient, "window": window, "responses": raw}, indent=2, sort_keys=True)}]},
                      "facts": facts}))

if __name__ == "__main__":
    main()
