#!/usr/bin/env python3
"""CourtListener search connector. stdin: {"query"? | "queries"?, "mode"?, "fixture"?}; stdout: connector JSON.
`queries` is several searches in one run, one per line (or separated by semicolons); a line may start with its own mode, for example
`opinions: "Roe v. Example"`. All of them are saved as ONE evidence item with a section and a results file per search.
Same endpoint, query and summary as the toolkit's earlier osint provider (REST v4 search, first page, at most 50 hits), so a rerun
of an old search returns the same records. Saves the hits as evidence (results.json plus a table); records no facts, because a
name hit is not an identification. Standard library only."""
import datetime as dt, json, os, re, sys, time, urllib.parse, urllib.request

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

def search(query, mode, after=""):
    token = os.environ.get("COURTLISTENER_API_TOKEN", "").strip()
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Token {token}"
    time.sleep(1.0)
    params = {"q": query, "type": TYPES[mode]}
    if after and mode != "people":                                   # newest first, so the 50 hits shown are the most recent ones
        y, m, d = after.split("-")
        params["oral" == mode and "argued_after" or "filed_after"] = f"{m}/{d}/{y}"
        params["order_by"] = "dateArgued desc" if mode == "oral" else "dateFiled desc"
    url = SEARCH + "?" + urllib.parse.urlencode(params)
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

MAX_QUERIES = 20

def parse_queries(a, default_mode):
    """[(mode, query)] from `query` and/or `queries`; each line may begin with `mode:`."""
    raw = [a.get("query") or ""] + [x for x in re.split(r"[\n;]", a.get("queries") or "")]
    out = []
    for line in raw:
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(dockets|opinions|oral|people)\s*:\s*(.+)$", line, re.I)
        mode, q = (m.group(1).lower(), m.group(2).strip()) if m else (default_mode, line)
        if (mode, q) not in out:
            out.append((mode, q))
    return out

def main():
    a = json.load(sys.stdin)
    mode = (a.get("mode") or "dockets").lower()
    if mode not in TYPES:
        raise SystemExit(f"unknown mode {mode!r} (use {', '.join(TYPES)})")
    todo = parse_queries(a, mode)
    if not todo:
        raise SystemExit("a query is required (query, or queries with one search per line)")
    if len(todo) > MAX_QUERIES:
        raise SystemExit(f"at most {MAX_QUERIES} searches in one run (got {len(todo)})")
    fetched = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    after = (a.get("filed_after") or "").strip()
    if after and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", after):
        raise SystemExit("filed_after must be a date (YYYY-MM-DD)")
    bodies = [json.load(open(a["fixture"])) if a.get("fixture") else search(q, m, after) for m, q in todo]
    if after and not any(b.get("results") for b in bodies):
        print(json.dumps({"unchanged": f"no cases on or after {after} matched {len(todo)} search(es)"})); return
    docs = [build(b, q, m, fetched) for b, (m, q) in zip(bodies, todo)]
    if len(docs) == 1:
        print(json.dumps(docs[0])); return
    ev = docs[0]["evidence"]
    lines = [f"# CourtListener: {len(docs)} searches", "", f"Source: {SITE} (public court records). Collected {fetched[:10]}.", "",
             "Name hits only: confirm a second identifier (case number, address, counsel) before attributing any of these to a person.", ""]
    used, originals = set(), []
    for d in docs:
        body = d["evidence"]["content_md"].split("\n")
        lines += ["## " + body[0].lstrip("# ").strip(), ""] + [x for x in body[1:] if x.startswith("Source:") or x.startswith("|")] + [""]
        for o in d["evidence"]["originals"]:
            name = o["filename"]
            while name in used:
                name = name.replace(".json", "-2.json")
            used.add(name); originals.append({**o, "filename": name})
    print(json.dumps({"evidence": {"title": f"CourtListener: {len(docs)} searches", "type": "records-api", "tier": "T1", "source_location": ev["source_location"],
                                   "collected": fetched[:10], "content_md": "\n".join(lines) + "\n", "originals": originals}, "facts": []}))

if __name__ == "__main__":
    main()
