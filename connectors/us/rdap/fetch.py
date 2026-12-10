#!/usr/bin/env python3
"""RDAP connector. stdin: {"target": "example.org" | "192.0.2.1", "fixture"?}; stdout: connector JSON.
Same source and summary as the toolkit's earlier osint provider (rdap.org follows the IANA bootstrap to the registry's RDAP server).
Saves the raw RDAP response and a readable summary of registration dates, status, registrar and name servers. Standard library only."""
import datetime as dt, ipaddress, json, sys, time, urllib.parse, urllib.request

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

def main():
    a = json.load(sys.stdin)
    target = (a.get("target") or "").strip().lower()
    if not target:
        raise SystemExit("a domain or IP address is required")
    if a.get("fixture"):
        data, url = json.load(open(a["fixture"])), f"https://rdap.example.org/domain/{target}"
    else:
        data, url = lookup(target)
    if not isinstance(data, dict):
        raise SystemExit("unexpected response shape from RDAP")
    today = dt.date.today().isoformat()
    md = [f"# RDAP: {target}", "", f"Source: {url} (public registry record). Collected {today}.", ""] + [f"- {l}" for l in lines_of(data)]
    print(json.dumps({"evidence": {"title": f"RDAP: {target}", "type": "records-api", "tier": "T1", "source_location": url, "collected": today,
                                   "content_md": "\n".join(md) + "\n", "originals": [{"filename": f"rdap-{target}.json", "text": json.dumps(data, indent=2, sort_keys=True)}]},
                      "facts": []}))

if __name__ == "__main__":
    main()
