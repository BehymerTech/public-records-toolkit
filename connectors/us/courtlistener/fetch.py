#!/usr/bin/env python3
"""CourtListener search connector. stdin: {"query", "mode"?, "fixture"?}; stdout: connector JSON.
Same endpoint, query and summary as the toolkit's earlier osint provider (REST v4 search, first page, at most 50 hits), so a rerun
of an old search returns the same records. Saves the hits as evidence (results.json plus a table); records no facts, because a
name hit is not an identification. Standard library only."""
import datetime as dt, json, os, sys, time, urllib.parse, urllib.request

SEARCH = "https://www.courtlistener.com/api/rest/v4/search/"
SITE = "https://www.courtlistener.com"
TYPES = {"dockets": "r", "opinions": "o", "oral": "oa", "people": "p"}
UA = "public-records-toolkit connector us-courtlistener"

def title(r):
    return r.get("caseName") or r.get("name") or r.get("case_name") or r.get("docketNumber") or "(untitled)"

def summary(r):
    parts = [r.get("court") or r.get("court_citation_string"),
             r.get("docketNumber") and f"docket {r['docketNumber']}",
             (r.get("dateFiled") or r.get("dateArgued")) and f"filed {r.get('dateFiled') or r.get('dateArgued')}",
             r.get("dateTerminated") and f"terminated {r['dateTerminated']}",
             r.get("suitNature") and f"nature {r['suitNature']}",
             r.get("party") and f"parties: {', '.join(r['party'][:8])}"]
    return " | ".join(str(p) for p in parts if p)

def search(query, mode):
    token = os.environ.get("COURTLISTENER_API_TOKEN", "").strip()
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Token {token}"
    time.sleep(1.0)
    url = SEARCH + "?" + urllib.parse.urlencode({"q": query, "type": TYPES[mode]})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429) and not token:
            raise SystemExit(f"CourtListener refused or rate-limited an anonymous call (HTTP {e.code}); set COURTLISTENER_API_TOKEN (free account at courtlistener.com)")
        raise

def build(body, query, mode, fetched):
    rows = body.get("results")
    if not isinstance(rows, list):
        raise SystemExit("unexpected response shape from CourtListener")
    results = []
    for r in rows[:50]:
        results.append({"result_type": "record", "title": title(r), "summary": summary(r) or "(no metadata)",
                        "url": SITE + r["absolute_url"] if r.get("absolute_url") else None,
                        "raw_json": {k: v for k, v in r.items() if k not in ("opinions", "recap_documents")},
                        "confidence": "medium", "tier": "T1", "source": "courtlistener"})
    if results and body.get("count"):
        results[0]["raw_json"]["total_count"] = body["count"]
    saved = {"provider": "courtlistener", "query": query, "mode": mode, "fetched_at": fetched, "results": results}
    lines = [f"# CourtListener {mode} search: {query}", "",
             f"Source: {SITE} (public court records). Collected {fetched[:10]}. {len(results)} hit(s) shown" + (f" of {body['count']}" if body.get("count") else "") + ".", "",
             "Name hits only: confirm a second identifier (case number, address, counsel) before attributing any of these to a person.", "",
             "| Case | Details | Link |", "|---|---|---|"]
    lines += [f"| {x['title'].replace('|', '/')} | {x['summary'].replace('|', '/')} | {x['url'] or ''} |" for x in results]
    slug = "".join(c if c.isalnum() else "-" for c in query.lower()).strip("-")[:40] or "search"
    return {"evidence": {"title": f"CourtListener {mode}: {query}", "type": "records-api", "tier": "T1", "source_location": SEARCH + "?" + urllib.parse.urlencode({"q": query, "type": TYPES[mode]}),
                         "collected": fetched[:10], "content_md": "\n".join(lines) + "\n",
                         "originals": [{"filename": f"results-{slug}.json", "text": json.dumps(saved, indent=2, sort_keys=True)}]},
            "facts": []}

def main():
    a = json.load(sys.stdin)
    query = (a.get("query") or "").strip()
    mode = (a.get("mode") or "dockets").lower()
    if not query:
        raise SystemExit("a query is required")
    if mode not in TYPES:
        raise SystemExit(f"unknown mode {mode!r} (use {', '.join(TYPES)})")
    body = json.load(open(a["fixture"])) if a.get("fixture") else search(query, mode)
    print(json.dumps(build(body, query, mode, dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))))

if __name__ == "__main__":
    main()
