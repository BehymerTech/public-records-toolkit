#!/usr/bin/env python3
"""Socrata SODA connector. stdin: {"domain", "dataset", "q"?, "where"?, "order"?, "limit"?, "fixture"?}; stdout: connector JSON.
API: GET https://<domain>/resource/<dataset>.json?$q=&$where=&$order=&$limit=&$offset= (SODA 2.x; verified live 2026-12-10 against a
public city payroll dataset: a JSON list of row objects). The optional SOCRATA_APP_TOKEN env var is sent as X-App-Token. Evidence only. Standard library only."""
import datetime as dt, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "public-records-toolkit/1.0 (https://github.com/BehymerTech/public-records-toolkit)"
TIMEOUT, PAGE = 60, 1000
DROP_KEY = re.compile(r"(ssn|social_sec|(?<!year_of_)(?<!year of )birth(?![ _]?year)|dob|phone|e_?mail)", re.I)

def get(domain, dataset, params):
    time.sleep(1.0)
    url = f"https://{domain}/resource/{dataset}.json?" + urllib.parse.urlencode(params)
    h = {"Accept": "application/json", "User-Agent": UA}
    if os.environ.get("SOCRATA_APP_TOKEN"):
        h["X-App-Token"] = os.environ["SOCRATA_APP_TOKEN"]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read().decode("utf-8", "replace")).get("message", "")
        except Exception:
            why = ""
        if "app_token" in why.lower() and os.environ.get("SOCRATA_APP_TOKEN"):
            raise SystemExit("Socrata rejected the app token (\"%s\"). Paste the App Token (a short string from the app tokens section of Developer Settings), not an API key secret; or clear it under Settings, API tokens to run without one." % why)
        raise SystemExit(f"Socrata portal {domain} answered HTTP {e.code} for dataset {dataset}" + {
            400: " (bad $where, $order or column name)", 401: " (the dataset is private)", 403: " (the dataset needs an app token or is private)",
            404: " (check the domain and dataset id)", 429: " (throttled: set SOCRATA_APP_TOKEN under Settings, API tokens)"}.get(e.code, ""))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise SystemExit(f"Socrata request failed for {domain}/{dataset}: {e}")
    if not isinstance(d, list):
        raise SystemExit(f"unexpected response shape from {domain} for dataset {dataset}")
    return d

def collect(a):
    rows = []
    while len(rows) < a["limit"]:
        p = {"$limit": min(PAGE, a["limit"] - len(rows)), "$offset": len(rows)}
        for k, v in (("$q", a.get("q")), ("$where", a.get("where")), ("$order", a.get("order") or ":id")):
            if v:
                p[k] = v
        got = get(a["domain"], a["dataset"], p)
        rows += got
        if len(got) < p["$limit"]:
            break
    return rows

def cell(v):
    return str(v if v is not None else "").replace("|", "/").replace("\n", " ")[:80]

def build(rows, a, collected):
    rows = [{k: v for k, v in r.items() if not DROP_KEY.search(k)} for r in rows]
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    shown = cols[:12]
    src = f"https://{a['domain']}/resource/{a['dataset']}.json"
    crit = "; ".join(f"{k} {a[k]}" for k in ("q", "where", "order") if a.get(k)) or "none"
    md = [f"# Socrata {a['domain']} / {a['dataset']}", "", f"Source: {src} (public open data). Collected {collected}. Filters: {crit}. {len(rows)} row(s)" + (" (limit reached; more may exist)" if len(rows) >= a["limit"] else "") + ".", ""]
    if shown:
        md += ["| " + " | ".join(shown) + " |", "|" + "---|" * len(shown)] + ["| " + " | ".join(cell(r.get(k)) for k in shown) + " |" for r in rows[:50]]
        if len(cols) > len(shown) or len(rows) > 50:
            md.append(f"\n_Showing {len(shown)} of {len(cols)} columns and the first {min(50, len(rows))} of {len(rows)} rows; the JSON original has everything._")
    return {"evidence": {"title": f"Socrata {a['domain']} {a['dataset']}", "type": "document", "tier": "T1", "source_location": src, "collected": collected, "content_md": "\n".join(md) + "\n",
                         "originals": [{"filename": f"{a['dataset']}.json", "text": json.dumps(rows, indent=1, sort_keys=True)}]}, "facts": []}

def main():
    a = json.load(sys.stdin)
    a["domain"] = (a.get("domain") or "").strip().lower()
    a["dataset"] = (a.get("dataset") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}", a["domain"]):
        raise SystemExit("domain must be a portal host name such as data.cityofchicago.org")
    if not re.fullmatch(r"[a-z0-9]{4}-[a-z0-9]{4}", a["dataset"]):
        raise SystemExit("dataset must be the four-by-four id, such as xzkq-xp2w")
    a["limit"] = max(1, min(int(a.get("limit") or 500), 5000))
    rows = json.load(open(a["fixture"])) if a.get("fixture") else collect(a)
    print(json.dumps(build(rows, a, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
