#!/usr/bin/env python3
"""BoardDocs vote connector. stdin: {"site", "committee", "from", "to", "limit"?, "board"?, "parent"?, "members"?, "fixture"?}; stdout: connector JSON.
Lists a committee's meetings, reads each meeting's detailed agenda text, and parses every resolution into a vote: subject, motion, mover,
seconder, result, counts and the roll call (who voted Yes, No, Abstain or was not present). Standard library only; requests 1 s apart.
The parsing is the toolkit's earlier board-votes script, unchanged in what it recognizes, so the same agendas give the same votes."""
import datetime as dt, html, http.cookiejar, json, re, sys, time, urllib.parse, urllib.request

UA = "Mozilla/5.0 public-records-toolkit connector us-boarddocs-votes"
KEYMAP = {"yes": "Yes", "no": "No", "abstain": "Abstain", "abstained": "Abstain", "not present at vote": "Absent", "absent": "Absent", "recuse": "Abstain", "recused": "Abstain"}
ROLL_KEY = re.compile(r"^\s*(Yes|No|Abstain(?:ed)?|Not Present at Vote|Absent|Recuse[d]?)\s*:\s*(.*)$", re.I)

def opener():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

def request(op, url, data=None):
    time.sleep(1.0)
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    with op.open(urllib.request.Request(url, data=body, headers={"User-Agent": UA}), timeout=120) as r:
        return r.read().decode("utf-8", "replace")

def to_text(h):
    h = re.sub(r"(?s)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"</(tr|p|div|li|h\d)>", "\n", h, flags=re.I)
    return re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))

def collect(a):
    site = a["site"].rstrip("/")
    if not site.startswith("https://"):
        raise SystemExit("site must be https")
    lo, hi = a["from"].replace("-", ""), a["to"].replace("-", "")
    op = opener()
    request(op, site + "/Public?open")
    meetings = json.loads(request(op, site + "/BD-GetMeetingsList?open", {"current_committee_id": a["committee"]}))
    meetings = [m for m in meetings if m.get("numberdate") and m.get("unique") and lo <= m["numberdate"] <= hi]
    meetings.sort(key=lambda m: m["numberdate"])
    limit = int(a.get("limit") or 40)
    agendas = {m["unique"]: request(op, f"{site}/PRINT-AgendaDetailed?open&id={m['unique']}") for m in meetings[:limit]}
    return {"site": site, "meetings": meetings, "agendas": agendas, "truncated": max(0, len(meetings) - limit)}

def canon_map(text):
    out = {}
    for ln in (text or "").splitlines():
        if "=" in ln:
            raw, good = ln.split("=", 1)
            out[re.sub(r"\s+", " ", raw).strip(" .;").lower()] = good.strip()
    return out

def parse_names(s):
    out = []
    for n in re.split(r",\s*", s.strip()):
        n = re.sub(r"\(.*?\)", "", n).strip()
        if n and not re.match(r"^(none|n/a)$", n, re.I):
            out.append(n)
    return out

def parse_meeting(t, mid, date):
    """Votes in one meeting's agenda text. Each is a dict; roll is {raw name: Yes|No|Abstain|Absent}."""
    items = list(re.finditer(r"\n[ \t]*Subject[ \t]*\n", t))
    votes, seq = [], 0
    for i, it in enumerate(items):
        end = items[i + 1].start() if i + 1 < len(items) else len(t)
        chunk = t[it.end():end]
        subj = chunk.split("\n", 1)[0].strip()
        cm = re.search(r"Category\s*\n\s*([^\n]+)", chunk)
        pos = 0
        for fm in re.finditer(r"Final Resolution:\s*([^\n]+)\n", chunk):
            before = chunk[pos:fm.start()]
            pos = fm.end()
            res = fm.group(1).strip()
            roll = {}
            for ln in chunk[fm.end():fm.end() + 1500].split("\n"):
                km = ROLL_KEY.match(ln)
                if km:
                    for n in parse_names(km.group(2)):
                        roll[n] = KEYMAP[km.group(1).lower()]
                elif ln.strip() != "":
                    break
            mv = re.findall(r"Motion by ([^,\n]+?),\s*second by ([^\.\n]+)", before)
            mover, second = (mv[-1][0].strip(), mv[-1][1].strip()) if mv else ("", "")
            motion = re.sub(r"\s+", " ", re.sub(r"Motion by .*", "", before.split("Motion & Voting")[-1], flags=re.S)).strip()[:600]
            counts = re.search(r"(\d+) Yes, (\d+) No, (\d+) Abstain, (\d+) Not Present", res)
            seq += 1
            votes.append({"seq": seq, "category": cm.group(1).strip() if cm else "", "subject": subj, "motion": motion, "mover": mover, "seconder": second,
                          "result": "Unanimous" if counts else res[:60], "counts": [int(x) for x in counts.groups()] if counts else None, "roll": roll,
                          "line": t.count("\n", 0, it.end() + fm.start()) + 1})
    return votes

def build(c, a, collected):
    fix = canon_map(a.get("members"))
    canon = lambda n: fix.get(re.sub(r"\s+", " ", n.replace("\xa0", " ")).strip(" .;").lower(), re.sub(r"\s+", " ", n.replace("\xa0", " ")).strip(" .;"))
    notes, originals, rows = [], [], []
    for m in c["meetings"]:
        if m["unique"] not in c["agendas"]:
            continue
        date = f"{m['numberdate'][:4]}-{m['numberdate'][4:6]}-{m['numberdate'][6:]}"
        text = to_text(c["agendas"][m["unique"]])
        originals.append({"filename": f"agenda-{m['numberdate']}-{m['unique']}.txt", "text": text})
        got = parse_meeting(text, m["unique"], date)
        rows.append(f"| {date} | {m.get('name', '')} | {len(got)} | {sum(1 for v in got if v['roll'])} |")
        for v in got:
            ballots = {canon(n): k for n, k in v["roll"].items()}
            tally = lambda k: sum(1 for x in ballots.values() if x == k)
            ys, ns, ab, ap = (v["counts"] if v["counts"] else (tally("Yes"), tally("No"), tally("Abstain"), tally("Absent")))
            body = [f"- Motion: {v['motion']}" if v["motion"] else "", f"- Moved by {canon(v['mover'])}, seconded by {canon(v['seconder'])}" if v["mover"] else "", f"- Result: {v['result']} ({ys} yes, {ns} no, {ab} abstain, {ap} not present)"]
            notes.append({"kind": "vote", "meeting_date": date, "meeting_type": m.get("name", ""), "title": v["subject"] or "(no subject)", "item_ref": v["category"],
                          "body_md": "\n".join(x for x in body if x) + f"\n\n_Roll call as printed in the agenda text, which can differ from the official minutes. Checked {collected}._",
                          "record_ref": f"boarddocs:{m['unique']}:{v['seq']}", "source_url": f"{c['site']}/PRINT-AgendaDetailed?open&id={m['unique']}",
                          "result": v["result"], "mover": canon(v["mover"]) if v["mover"] else "", "seconder": canon(v["seconder"]) if v["seconder"] else "",
                          "yes_n": ys, "no_n": ns, "abstain_n": ab, "absent_n": ap, "ballots": ballots})
    md = (f"# BoardDocs votes {a['from']} to {a['to']}\n\nSource: {c['site']} (public). Collected {collected}. {len(notes)} vote(s) from {len(rows)} meeting(s).\n\n"
          "| Date | Meeting | Votes | With a roll call |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")
    if c.get("truncated"):
        md += f"\n{c['truncated']} more meeting(s) in range were not read (per-run limit). Run again with a narrower range.\n"
    doc = {"evidence": {"title": f"BoardDocs votes {a['from']} to {a['to']}", "type": "document", "tier": "T1", "source_location": c["site"], "collected": collected,
                        "content_md": md, "originals": originals}, "facts": [], "board_notes": notes}
    if a.get("board"):
        doc["board"] = {"name": a["board"], "parent": a.get("parent", "")}
    return doc

def main():
    a = json.load(sys.stdin)
    c = json.load(open(a["fixture"])) if a.get("fixture") else collect(a)
    print(json.dumps(build(c, a, dt.date.today().isoformat())))

if __name__ == "__main__":
    main()
