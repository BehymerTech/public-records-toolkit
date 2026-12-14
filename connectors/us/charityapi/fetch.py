#!/usr/bin/env python3
"""CharityAPI.org connector (https://docs.charityapi.org). stdin: {"terms"?, "eins"?, "state"?, "city"?, "canary"?, "known"?, "fixture"?}; the key is in $CHARITYAPI_KEY.
GET /api/organizations/search/:term (optional state, city) and GET /api/organizations/:ein, key in the `apikey` header. Each record is compared with `known` (what the case
already holds for that EIN, supplied by the runner): a record that is new to the case or differs from it is filed, with the differences listed; when nothing differs the
output is {"unchanged": "..."} and nothing is filed. A check on a known organization (Mozilla Foundation) runs first so a bad key, a test key (it returns made-up data) or a
changed API stops the run with an error rather than looking like "no results". Facts use the same fields and value formats as us-irs-eo-bmf, so the two are interchangeable.
As there, a name-search result is recorded only when its own name is the term (give or take "The" and trailing words like Inc, Foundation or Club), or when it is
already in the case or was asked for by EIN; other results are listed in the evidence and not recorded (`record_all: true` records them all).
Standard library only."""
import datetime as dt, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

BASE = "https://api.charityapi.org"
UA = "public-records-toolkit connector us-charityapi"
CANARY_EIN, CANARY_NAME = "200097189", "MOZILLA"            # the Mozilla Foundation: long-standing, large, unlikely to disappear
STATUS = {"01": "unconditional exemption", "02": "conditional exemption", "12": "trust described in section 4947(a)(2)", "25": "organization terminating its exempt status"}
FIELDS = ("address", "care_of", "ntee_code", "irs_ruling_year", "irs_status", "irs_subsection", "irs_asset_amount", "irs_income_amount", "irs_revenue_amount")
LABEL = {"address": "address", "care_of": "care of", "ntee_code": "NTEE code", "irs_ruling_year": "ruling date", "irs_status": "IRS status", "irs_subsection": "subsection",
         "irs_asset_amount": "assets", "irs_income_amount": "income", "irs_revenue_amount": "revenue"}

class Api:
    def __init__(self, key, fixture=None):
        self.key, self.fixture, self.last = key, fixture, 0.0
    def get(self, path, params=None):
        if self.fixture is not None:
            return self.offline(path, params or {})
        wait = 0.4 - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"apikey": self.key, "Accept": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SystemExit("CharityAPI refused the key (HTTP %d). Check the CharityAPI key under Settings, API tokens: it must be the live key (starts live-)." % e.code)
            if e.code == 429:
                raise SystemExit("CharityAPI rate limit reached (free plan: 200 requests an hour). Run again later or use fewer terms.")
            if e.code == 404:
                return {"data": None}
            raise SystemExit(f"CharityAPI answered HTTP {e.code} for {path}")
        except (urllib.error.URLError, OSError) as e:
            raise SystemExit(f"could not reach CharityAPI: {e}")
        finally:
            self.last = time.time()
        try:
            return json.loads(body)
        except ValueError:
            raise SystemExit(f"CharityAPI answered something that is not JSON for {path}")
    def offline(self, path, params):
        fx = self.fixture
        if path.startswith("/api/organizations/search/"):
            return {"data": fx.get("search", {}).get(urllib.parse.unquote(path.rsplit("/", 1)[1]).lower(), [])}
        ein = path.rsplit("/", 1)[1]
        return {"data": fx.get("orgs", {}).get(ein)}

def digits(x):
    return re.sub(r"\D", "", str(x or ""))

def squash(x):
    return re.sub(r"[^A-Z0-9]", "", str(x or "").upper())

GENERIC = {"THE", "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LLC", "LTD", "LIMITED", "FOUNDATION", "FUND", "ASSOCIATION", "ASSN",
           "CLUB", "BOOSTERS", "BOOSTER", "SOCIETY", "ORGANIZATION", "ORG", "NFP", "NONPROFIT"}

def core(name):
    """The same name rule as us-irs-eo-bmf: no punctuation, no leading "The", no trailing generic words."""
    toks = re.findall(r"[A-Z0-9]+", str(name).upper().replace("&", " AND "))
    if toks and toks[0] == "THE":
        toks = toks[1:]
    while toks and toks[-1] in GENERIC:
        toks.pop()
    return "".join(toks)

def money(v):
    return "" if v in (None, "") else str(int(v)) if str(v).lstrip("-").isdigit() else str(v)

def normalize(r):
    """One API record as the case's facts (same fields and formats as the IRS file connector, so either source compares equal)."""
    code = lambda v, n: "" if v in (None, "") else str(v).zfill(n)
    place = (str(r.get("state") or "").strip() + " " + str(r.get("zip") or "").strip()).strip()
    status = code(r.get("status"), 2)
    return {"name": " ".join(str(r.get("name") or "").split()), "ein": digits(r.get("ein")),
            "address": ", ".join(x for x in (str(r.get("street") or "").strip(), str(r.get("city") or "").strip(), place) if x),
            "care_of": str(r.get("ico") or "").strip(), "ntee_code": str(r.get("ntee_cd") or "").strip(), "irs_ruling_year": code(r.get("ruling"), 6),
            "irs_status": status, "irs_subsection": code(r.get("subsection"), 2), "irs_asset_amount": money(r.get("asset_amt")),
            "irs_income_amount": money(r.get("income_amt")), "irs_revenue_amount": money(r.get("revenue_amt")), "_status_note": STATUS.get(status, "")}

def differences(n, known):
    """[(label, was, now)] between a normalized record and what the case holds for that EIN; None when the EIN is not in the case at all."""
    rec = known.get(n["ein"])
    if rec is None:
        return None
    out = []
    if squash(rec.get("_name")) != squash(n["name"]):
        out.append(("name", rec.get("_name", ""), n["name"]))
    for f in FIELDS:
        have, now = rec.get(f) or [], n[f]
        if now and now not in have:
            out.append((LABEL[f], "; ".join(have) or "not recorded", now))
    return out

def canary(api):
    r = (api.get("/api/organizations/" + CANARY_EIN) or {}).get("data")
    if not isinstance(r, dict) or digits(r.get("ein")) != CANARY_EIN or CANARY_NAME not in str(r.get("name", "")).upper():
        raise SystemExit("CharityAPI check failed: looking up the Mozilla Foundation (EIN 20-0097189) did not return it. The key may be a test key (those return made-up data), "
                         "revoked, or the API has changed. Nothing was searched.")

def run(a, key):
    fx = json.load(open(a["fixture"])) if a.get("fixture") else None
    if fx is None:
        if not key:
            raise SystemExit("no CharityAPI key: enter it under Settings, API tokens")
        if key.startswith("test-"):
            raise SystemExit("that is the CharityAPI test key, which returns made-up data. Enter the live key (starts live-).")
    terms = [t.strip() for t in re.split(r"[,\n]", str(a.get("terms") or "")) if t.strip()]
    eins = [digits(e) for e in re.split(r"[,\s]+", str(a.get("eins") or "")) if digits(e)]
    if not terms and not eins:
        raise SystemExit("give at least one name (terms) or EIN (eins)")
    if any(len(t) < 3 for t in terms) or any(len(e) != 9 for e in eins):
        raise SystemExit("each name needs at least 3 characters and each EIN 9 digits")
    known = {digits(k): v for k, v in (a.get("known") or {}).items()}
    api = Api(key, fx)
    if str(a.get("canary", True)).lower() not in ("false", "0", "no"):
        if fx is None:
            canary(api)
        elif "canary" in fx:                                           # an offline fixture checks only when it carries the canary's answer
            canary(Api(key, {"orgs": {CANARY_EIN: fx["canary"]}}))
    found, notes, by_term = {}, [], set()
    record_all = str(a.get("record_all", "")).lower() in ("true", "1", "yes")
    params = {k: v for k, v in (("state", str(a.get("state") or "").upper()[:2]), ("city", str(a.get("city") or "").strip())) if v}
    for t in terms:
        rows = [r for r in ((api.get("/api/organizations/search/" + urllib.parse.quote(t, safe=""), params) or {}).get("data") or []) if isinstance(r, dict) and r.get("ein")]
        notes.append(f"{t}: {len(rows)} result{'s' if len(rows) != 1 else ''}")
        for r in rows:
            found.setdefault(digits(r["ein"]), r)
            by_term.add((digits(r["ein"]), t))
    gone = []
    for e in eins:
        r = (api.get("/api/organizations/" + e) or {}).get("data")
        if isinstance(r, dict) and r.get("ein"):
            found.setdefault(digits(r["ein"]), r)
            notes.append(f"EIN {e}: listed")
        else:
            notes.append(f"EIN {e}: not listed as a current nonprofit (never listed, or its exemption was revoked or ended; the IRS revocation list and ProPublica Nonprofit Explorer show past status)")
            if e in known:
                gone.append(e)
    asked = set(eins)
    def wanted(e, r):
        if e in asked or e in known or record_all:
            return True
        return any(core(r.get("name") or "") == core(t) and core(t) for ee, t in by_term if ee == e)
    skipped = [normalize(r) for e, r in found.items() if not wanted(e, r)]
    found = {e: r for e, r in found.items() if wanted(e, r)}
    new, changed = [], []
    for e, r in found.items():
        n = normalize(r)
        d = differences(n, known)
        (new if d is None else changed if d else []).append((n, r, d))
    today = dt.date.today().isoformat()
    skipped_note = f" {len(skipped)} other result(s) only partly match a name and were not recorded." if skipped else ""
    if not (new or changed or gone):
        return {"unchanged": f"checked {today}: " + "; ".join(notes) + ". " + (f"{len(found)} matching record(s), all identical to the case." if found else "No matching records.") + skipped_note}
    md = [f"# CharityAPI.org: {len(new)} new, {len(changed)} changed, {len(gone)} no longer listed", "", f"Source: {BASE} (IRS Business Master File, monthly). Collected {today}. Searched: " + "; ".join(notes) + ".", ""]
    facts = []
    for label, rows in (("New to the case", new), ("Different from the case", changed)):
        for n, r, d in rows:
            md += [f"## {label}: {n['name']} (EIN {n['ein'][:2]}-{n['ein'][2:]})", f"- {n['address']}; NTEE {n['ntee_code'] or 'none'}; ruling {n['irs_ruling_year'] or 'none'}; assets {n['irs_asset_amount'] or 'none'}; income {n['irs_income_amount'] or 'none'}"]
            md += [f"- {w}: was {was}, now {now}" for w, was, now in (d or [])]
            md.append("")
            for f in ("ein",) + FIELDS:
                if n[f]:
                    facts.append({"entity_type": "Business", "name": n["name"], "field": f, "value": n[f], "record_ref": f"ein:{n['ein']}", "match": {"field": "ein", "value": n["ein"]},
                                  "note": (f"IRS code {n['irs_status']}: {n['_status_note']}" if f == "irs_status" and n["_status_note"] else "")})
    if skipped:
        md += ["## Listed, not recorded", "", "These results only partly match a name searched for, so they were not added to the case. To add one, run again with its EIN in `eins`.", ""]
        md += [f"- {n['name']} (EIN {n['ein'][:2]}-{n['ein'][2:]}), {n['address'] or 'no address'}" for n in skipped] + [""]
    for e in gone:
        md += [f"## No longer listed: {known[e].get('_name', e)} (EIN {e[:2]}-{e[2:]})", "- The EIN lookup returned no current nonprofit; the case still holds the earlier record.", ""]
    title = f"CharityAPI: {', '.join(terms + eins)}"[:150]
    return {"evidence": {"title": title, "type": "records-api", "tier": "T1", "source_location": BASE + "/api/organizations", "collected": today, "content_md": "\n".join(md),
                         "originals": [{"filename": f"charityapi-{today}.json", "text": json.dumps({"collected": today, "searched": notes, "records": [r for _, r, _ in new + changed]}, indent=2)}]}, "facts": facts}

def main():
    a = json.load(sys.stdin)
    print(json.dumps(run(a, os.environ.get("CHARITYAPI_KEY", "").strip())))

if __name__ == "__main__":
    main()
