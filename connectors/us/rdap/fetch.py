#!/usr/bin/env python3
"""RDAP connector. stdin: {"target": "example.org" | "192.0.2.1", "fixture"?}; stdout: connector JSON.
Same source and summary as the toolkit's earlier osint provider (rdap.org follows the IANA bootstrap to the registry's RDAP server).
Saves the raw RDAP response and a readable summary of registration dates, status, registrar and name servers. Standard library only."""
import datetime as dt, ipaddress, json, re, sys, time, urllib.parse, urllib.request

UA = "public-records-toolkit connector us-rdap"

def is_ip(v):
    try:
        ipaddress.ip_address(v.strip()); return True
    except ValueError:
        return False

def vcard_name(entity):
    for item in (entity.get("vcardArray") or [None, []])[1] or []:
        if isinstance(item, list) and item and item[0] == "fn":
            return str(item[-1])
    return ""

def lines_of(data):
    out = [f"{k}: {data[k]}" for k in ("ldhName", "name", "handle", "startAddress", "endAddress", "country") if data.get(k)]
    out += [f"{ev.get('eventAction')}: {ev.get('eventDate')}" for ev in data.get("events") or []]
    out += [f"status: {s}" for s in data.get("status") or []]
    for ent in data.get("entities") or []:
        roles = ",".join(ent.get("roles") or [])
        name = vcard_name(ent) or ent.get("handle", "")
        if roles or name:
            out.append(f"{roles or 'entity'}: {name}")
    ns = [n.get("ldhName") for n in data.get("nameservers") or [] if n.get("ldhName")]
    if ns:
        out.append("nameservers: " + ", ".join(ns))
    return out

def lookup(target):
    kind = "ip" if is_ip(target) else "domain"
    time.sleep(1.0)
    req = urllib.request.Request(f"https://rdap.org/{kind}/{urllib.parse.quote(target)}", headers={"Accept": "application/rdap+json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace")), r.geturl()

MAX_TARGETS = 30

def parse_targets(a):
    """Domains or IPs from `target` and/or `targets` (one per line, or separated by commas or semicolons), lowercased, without repeats."""
    out = []
    for t in [a.get("target") or ""] + re.split(r"[\n,;]", a.get("targets") or ""):
        t = t.strip().lower()
        if t and t not in out:
            out.append(t)
    return out

def one(target, fixture, today):
    if fixture:
        data, url = json.load(open(fixture)), f"https://rdap.example.org/domain/{target}"
    else:
        data, url = lookup(target)
    if not isinstance(data, dict):
        raise SystemExit("unexpected response shape from RDAP")
    return data, url

def main():
    a = json.load(sys.stdin)
    targets = parse_targets(a)
    if not targets:
        raise SystemExit("a domain or IP address is required (target, or targets with one per line)")
    if len(targets) > MAX_TARGETS:
        raise SystemExit(f"at most {MAX_TARGETS} targets in one run (got {len(targets)})")
    today = dt.date.today().isoformat()
    sections, originals, failed = [], [], []
    for t in targets:
        try:
            data, url = one(t, a.get("fixture"), today)
        except (SystemExit, OSError, ValueError) as e:                 # one bad domain must not lose the others
            failed.append((t, str(e)[:200])); continue
        sections.append((t, url, lines_of(data)))
        originals.append({"filename": f"rdap-{t}.json", "text": json.dumps(data, indent=2, sort_keys=True)})
    if not sections:
        raise SystemExit("; ".join(f"{t}: {e}" for t, e in failed))
    if len(targets) == 1:
        t, url, ls = sections[0]
        md = [f"# RDAP: {t}", "", f"Source: {url} (public registry record). Collected {today}.", ""] + [f"- {l}" for l in ls]
        title, loc = f"RDAP: {t}", url
    else:
        md = [f"# RDAP: {len(sections)} registration records", "", f"Public registry records, found through rdap.org. Collected {today}.", ""]
        for t, url, ls in sections:
            md += [f"## {t}", "", f"Source: {url}", ""] + [f"- {l}" for l in ls] + [""]
        for t, e in failed:
            md += [f"## {t}", "", f"Not retrieved: {e}", ""]
        title, loc = f"RDAP: {', '.join(t for t, _, _ in sections)}"[:120], sections[0][1]
    print(json.dumps({"evidence": {"title": title, "type": "records-api", "tier": "T1", "source_location": loc, "collected": today,
                                   "content_md": "\n".join(md) + "\n", "originals": originals}, "facts": []}))

if __name__ == "__main__":
    main()
