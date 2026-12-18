"""Full capture of pages that need a login (social media and similar), with a running history. Standard library only.

The web capture (datastore/capture.py) cannot read a page that asks for a login. It hands the address to the AI pass as a Triage task (ref CAP-n; queue_capture),
whose instructions are the `social-capture` skill (skills/social-capture/SKILL.md): in a browser the investigator is signed in to, check the login, record the page
with the ArchiveWeb.page extension (a .wacz) and read what is visible (followers, following, friends, posts with their dates, text, tags). This module is the
deterministic part, everything that does not need judgment:

  platform / needs_login      what site an address is, and whether it is one that shows nothing without a login
  last_capture / plan         when the page was last captured and what to do this time (the first capture is complete; later ones go back only to the last capture date)
  check_harvest               the harvest the browser produced: refused unless it was taken while signed in and holds something
  ingest                      files the .wacz and a text report as evidence, records what is NEW since the last capture (table social_items), and proposes links
                              (follows, friends with, tagged in a post by, family) to records the case already holds. Nothing is added to the case: every proposal waits in Triage.
  relation_statements         "my son Jaylen Smith" in a post: the relationship words and the name they point at (family relationships are targets; each is a lead to confirm)

Harvest file (JSON, written by the browser step): {url, platform, captured_at, logged_in, account: {name, handle, followers_count, following_count},
followers: [{name, handle, url}], following: [...], friends: [...], posts: [{id, url, date, text, tags: [{name, handle}], hashtags: [], location}], scrolled: {posts, reached_end, reached_date}}."""
import datetime as dt, hashlib, json, re, shutil, zipfile
from pathlib import Path
from urllib.parse import urlsplit
from . import store

LOGIN_SITES = {"facebook.com": "Facebook", "fb.com": "Facebook", "instagram.com": "Instagram", "linkedin.com": "LinkedIn", "x.com": "X", "twitter.com": "X",
               "tiktok.com": "TikTok", "threads.net": "Threads", "snapchat.com": "Snapchat", "nextdoor.com": "Nextdoor", "pinterest.com": "Pinterest", "reddit.com": "Reddit"}
RELATIONS = ("wife", "husband", "spouse", "son", "daughter", "mother", "father", "mom", "dad", "brother", "sister", "cousin", "aunt", "uncle", "grandmother", "grandfather",
             "grandson", "granddaughter", "nephew", "niece", "fiance", "fiancee", "fiancé", "fiancée", "boyfriend", "girlfriend", "partner", "stepson", "stepdaughter", "stepmother",
             "stepfather", "mother-in-law", "father-in-law", "brother-in-law", "sister-in-law", "son-in-law", "daughter-in-law", "godmother", "godfather", "grandma", "grandpa")
REL_RE = re.compile(r"\b(?:my|our)\s+(" + "|".join(sorted(RELATIONS, key=len, reverse=True)) + r")\b", re.I)
NAME_RE = re.compile(r"\s*(?:,|-|:|is|named|name is)?\s*((?:[A-Z][a-zA-Z'’.-]+)(?:\s+[A-Z][a-zA-Z'’.-]+){0,2})")
SLUG_RE = re.compile(r"[^a-z0-9]+")

def host(url):
    h = (urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h

def platform(url):
    h = host(url)
    for dom, name in LOGIN_SITES.items():
        if h == dom or h.endswith("." + dom):
            return name
    return ""

def title(url, label, what, date):
    """A human title for a capture's evidence item: "Instagram: Harbor Note Club (full capture, 2026-12-13)"."""
    site = platform(url) or host(url)
    label = str(label or "").strip() or url
    if site and label.endswith(f" ({site})"):
        label = label[: -len(site) - 3]
    return f"{site}: {label} ({what}, {date})" if site and site.lower() not in label.lower() else f"{label} ({what}, {date})"

def needs_login(url, reason="", status=200):
    """True when a failed plain capture is down to a login: a known login site, an HTTP 401/403/999, or a page that is a login form or asks for scripts."""
    r = (reason or "").lower()
    return bool(platform(url)) or status in (401, 403, 999) or "login" in r or "log in" in r or "asks the visitor" in r

def key(url):
    """The address without scheme, www, query, fragment or trailing slash: two spellings of one page share a key."""
    s = urlsplit(url.strip())
    h = (s.hostname or "").lower()
    return (h[4:] if h.startswith("www.") else h) + s.path.rstrip("/").lower()

def slug(url):
    return SLUG_RE.sub("-", key(url)).strip("-")[:60] or "page"

def last_capture(con, url):
    """{date, ev_id} of the most recent capture of this page that was filed (a full capture or a plain one), or None."""
    k = key(url)
    best = None
    for u, ev, cap in con.execute("SELECT url, ev_id, captured FROM web_captures WHERE status IN ('filed','unchanged','duplicate') AND ev_id!='' ORDER BY captured, rowid"):
        if key(u) == k:
            best = {"date": cap[:10], "ev_id": ev}
    return best

def open_task(con, url):
    """The ref of a capture task for this page that is still open (so an address is handed over once), or ''."""
    k = key(url)
    for ref, title, status in con.execute("SELECT ref, title, status FROM actions WHERE ref LIKE 'CAP-%' AND status!='complete'"):
        if key(title.rsplit(": ", 1)[-1]) == k:
            return ref
    return ""

def queue_capture(con, url, why, entity_id=None):
    """Hand a page the plain capture could not read to the AI pass. Returns {ref, new, ...}. One open task per page."""
    from . import aiqueue
    ref = open_task(con, url)
    if ref:
        return {"ref": ref, "new": False}
    n = con.execute("SELECT COUNT(*) FROM actions WHERE ref LIKE 'CAP-%'").fetchone()[0] + 1
    while con.execute("SELECT 1 FROM actions WHERE ref=?", (f"CAP-{n}",)).fetchone():
        n += 1
    step = (f"Sign in to {platform(url) or host(url)} on Workflows > Browser capture (or test the saved login), then capture the page again from the record's Web capture box. "
            f"The capture closes this task and is reviewed as its evidence item (DOC-EV-n). Why it was not captured: {why}")
    aid = aiqueue.add_task(con, f"Capture a page that needs a login ({platform(url) or host(url)}): {url}", step, subject_entity_id=entity_id or None, ref=f"CAP-{n}")
    if aid:                                                              # only a person can sign in: the AI pass has nothing to read until the page is captured
        con.execute("UPDATE actions SET ai_class='human', ai_class_basis='auto: needs a sign-in', ai_state='' WHERE id=?", (aid,))
    con.commit()
    return {"ref": f"CAP-{n}", "new": bool(aid), "action_id": aid}

def plan(con, case_dir, url):
    """What the capture step needs to know: the platform, the last capture and where to stop scrolling, the staging folder and the login signs to look for."""
    last = last_capture(con, url)
    seen = con.execute("SELECT 1 FROM social_items WHERE page_key=? AND kind='post' LIMIT 1", (key(url),)).fetchone()
    stage = Path(case_dir) / "investigation" / "evidence" / "social-staging" / slug(url)
    return {"url": url, "platform": platform(url) or host(url), "last_capture": last, "mode": "incremental" if last else "full",
            "stop_when_posts_older_than": last["date"] if (last and seen) else "",       # no posts harvested yet: the first harvest takes them all
            "capture_is_done_by": "the toolkit's browser service (Workflows > Browser capture), not the AI pass: do not look for a browser tool or the skill; read the evidence named on the task", "followers": "list every visible follower, following and friend, always (they are compared with the previous capture)",
            "staging_folder": str(stage), "harvest_file": str(stage / "harvest.json"), "skill": "social-capture",
            "ingest": f"python3 tools/social_capture.py ingest <case> --url '{url}' --harvest {stage / 'harvest.json'} --wacz <the .wacz the extension saved> [--entity <id>] [--task <CAP ref>]"}

def check_harvest(h):
    """Problems that make a harvest unusable (empty list = fine): not signed in, a login wall's text, or nothing captured."""
    from . import capture
    if not isinstance(h, dict):
        return ["the harvest is not a JSON object"]
    out = []
    if h.get("logged_in") is not True:
        out.append("the browser was not signed in when the page was read: sign in to the site in Chrome and run the capture again")
    if not (h.get("posts") or h.get("followers") or h.get("following") or h.get("friends")):
        out.append("the harvest holds no posts and no followers, following or friends")
    why = capture.wall_reason(str(h.get("page_text", ""))[:3000], "", 200, check_length=False) if h.get("page_text") else ""
    if why:
        out.append("what was read is a login wall (" + why + ")")
    return out

def _sha(*parts):
    return hashlib.sha256("\x1f".join(str(p).strip().lower() for p in parts).encode()).hexdigest()[:24]

def _people(h, kinds=("followers", "following", "friends")):
    for kind in kinds:
        for p in h.get(kind) or []:
            if isinstance(p, dict) and (p.get("name") or p.get("handle")):
                yield kind[:-1] if kind.endswith("s") else kind, p

def relation_statements(text, tags=()):
    """[{relation, name, sentence}] from "my son Jaylen Smith", "my wife @handle" or "happy birthday to my sister" (+ the post's single tag, when it has exactly one)."""
    out = []
    for m in REL_RE.finditer(text or ""):
        rest = text[m.end():m.end() + 70]
        n = NAME_RE.match(rest)
        name = n.group(1).strip() if n and not REL_RE.match(n.group(1)) else ""
        if not name and len(tags) == 1:
            name = (tags[0].get("name") or tags[0].get("handle") or "").strip()
        if not name:
            h = re.match(r"\s*@([\w.]+)", rest)
            name = h.group(1) if h else ""
        s = max(text.rfind(".", 0, m.start()), text.rfind("!", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
        e = [i for i in (text.find(".", m.end()), text.find("!", m.end()), text.find("\n", m.end())) if i >= 0]
        sentence = re.sub(r"\s+", " ", text[s:(min(e) + 1 if e else len(text))]).strip()[:240]
        out.append({"relation": m.group(1).lower(), "name": name, "sentence": sentence})
    return out

def diff(con, page_key, h, capture_id, today):
    """Compare a harvest with what earlier captures of the page held. Records every item (table social_items) and returns what is new: {followers: [...], posts: [...]}."""
    seen = {(k, i): n for k, i, n in con.execute("SELECT kind, item_key, 0 FROM social_items WHERE page_key=?", (page_key,))}
    had_any = bool(seen)
    new = {"people": [], "posts": []}
    for kind, p in _people(h):
        ik = _sha(p.get("handle") or p.get("name"), p.get("url", ""))
        if (kind, ik) in seen:
            con.execute("UPDATE social_items SET last_seen=?, last_capture=? WHERE page_key=? AND kind=? AND item_key=?", (today, capture_id, page_key, kind, ik))
        else:
            con.execute("INSERT INTO social_items(page_key,kind,item_key,label,first_seen,last_seen,first_capture,last_capture) VALUES (?,?,?,?,?,?,?,?)",
                        (page_key, kind, ik, f"{p.get('name', '')} {p.get('handle', '')}".strip()[:200], today, today, capture_id, capture_id))
            new["people"].append((kind, p))
    for p in h.get("posts") or []:
        if not isinstance(p, dict):
            continue
        ik = _sha(p.get("id") or p.get("url") or (p.get("date", "") + str(p.get("text", ""))[:200]))
        if ("post", ik) in seen:
            con.execute("UPDATE social_items SET last_seen=?, last_capture=? WHERE page_key=? AND kind='post' AND item_key=?", (today, capture_id, page_key, ik))
        else:
            con.execute("INSERT INTO social_items(page_key,kind,item_key,label,first_seen,last_seen,first_capture,last_capture) VALUES (?,?,?,?,?,?,?,?)",
                        (page_key, "post", ik, f"{p.get('date', '')} {str(p.get('text', ''))[:120]}".strip(), today, today, capture_id, capture_id))
            new["posts"].append(p)
    new["first"] = not had_any
    return new

def report(h, account_label, captured, last, new, since_note=""):
    """The text report filed beside the .wacz: every line states one thing and names the account, so a proposal can quote it word for word. Also returns the proposal
    candidates [(kind, line, display_name, handle)]."""
    lines, cands = [], []
    acc = h.get("account") or {}
    lines += [f"Capture of {h.get('url', '')} ({h.get('platform', '')}), account {account_label}", f"Captured {captured} while signed in to {h.get('platform', 'the site')}; {'first capture' if not last else 'previous capture ' + last['date'] + ' (' + last['ev_id'] + ')'}.",
              f"{account_label}: {acc.get('name', '')} {acc.get('handle', '')}; followers shown on the page: {acc.get('followers_count', 'not shown')}; following shown: {acc.get('following_count', 'not shown')}.",
              "Harvest: " + ", ".join(f"{len(h.get(k) or [])} {k}" for k in ("followers", "following", "friends", "posts")) + f"; scrolled: {json.dumps(h.get('scrolled') or {})}.",
              f"New since the last capture: {len(new['people'])} people and {len(new['posts'])} posts." if last else "Everything below is new (a first capture).", ""]
    for kind, p in _people(h):
        label = {"follower": "follower", "following": "following", "friend": "friend"}[kind]
        line = f"{account_label} {label}: {p.get('name', '')} ({p.get('handle', '')}) {p.get('url', '')}".replace("()", "").strip()
        lines.append(line + ("   [new]" if last and (kind, p) in [(k, q) for k, q in new["people"]] else ""))
        cands.append((kind, line, p.get("name") or p.get("handle"), p.get("handle", "")))
    lines.append("")
    newposts = {id(p) for p in new["posts"]}
    for p in h.get("posts") or []:
        if not isinstance(p, dict):
            continue
        text = re.sub(r"\s+", " ", str(p.get("text", ""))).strip()
        lines.append(f"Post by {account_label} on {p.get('date', 'undated')} {p.get('url', '')}: {text}" + ("   [new]" if last and id(p) in newposts else ""))
        tags = [t for t in (p.get("tags") or []) if isinstance(t, dict)]
        for t in tags:
            line = f"Tagged in post {p.get('date', 'undated')} by {account_label}: {t.get('name', '')} ({t.get('handle', '')})".replace("()", "").replace(" )", ")")
            lines.append("  " + line); cands.append(("tag", line, t.get("name") or t.get("handle"), t.get("handle", "")))
        if p.get("hashtags"):
            lines.append("  Hashtags: " + " ".join(p["hashtags"]))
        if p.get("location"):
            lines.append(f"  Location: {p['location']}")
        for r in relation_statements(text, tags):
            line = f"Relationship statement in post {p.get('date', 'undated')} by {account_label}: {r['sentence']}"
            lines.append("  " + line); cands.append(("family:" + r["relation"], line, r["name"], ""))
    return "\n".join(lines) + "\n", cands

def _wacz_ok(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    except (zipfile.BadZipFile, OSError):
        return "is not a .wacz (not a zip file)"
    return "" if any(n.endswith("pages.jsonl") for n in names) or "datapackage.json" in names else "is a zip file but not a web archive (.wacz): it has no pages list"

def ingest(case_dir, url, harvest, wacz=None, entity_id="", task_ref="", connectors_root=None, when=None, actor=""):
    """File a capture the browser step produced. Returns {ev_ids, new, proposals, problems, summary}. Raises ValueError when the harvest or file is unusable."""
    from runner import pipeline
    from . import capture, enrich, entity_match
    case = Path(case_dir)
    h = json.loads(Path(harvest).read_text()) if isinstance(harvest, (str, Path)) else harvest
    bad = check_harvest(h)
    if bad:
        raise ValueError("; ".join(bad))
    if wacz:
        w = _wacz_ok(wacz)
        if w:
            raise ValueError(f"{wacz} {w}")
    root = Path(connectors_root) if connectors_root else Path(__file__).resolve().parents[1] / "connectors"
    con = store.connect(case / "datastore" / "case.db")
    try:
        now = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        today = now[:10]
        page_key = key(url)
        last = last_capture(con, url)
        ent = None
        if entity_id:
            ent = con.execute("SELECT name FROM entities WHERE id=?", (entity_id,)).fetchone()
            if not ent:
                raise ValueError("no such record to tie the capture to")
        label = ent[0] if ent else (f"@{(h.get('account') or {}).get('handle', '').lstrip('@')} ({platform(url) or host(url)})" if (h.get("account") or {}).get("handle") else url)
        cap_id = store.new_id()
        new = diff(con, page_key, h, cap_id, today)
        text, cands = report(h, label, now, last, new)
        con.rollback()                                       # only a read so far: the dropbox's own connection must be free to write; the items are recorded once the files are filed
        stem = f"social-{slug(url)}-{today.replace('-', '')}"
        src = {"connector": "tool-web-capture", "url": url, "captured": now}
        ev_ids, stored = [], []
        if wacz:
            stored.append(pipeline.accept(case, stem + ".wacz", Path(wacz).read_bytes(), source={**src, "title": title(url, label, "full capture", today),
                          "ref": f"recorded with the ArchiveWeb.page extension in a signed-in browser {now}; " + ("everything visible" if not last else f"changes since {last['date']}")}))
        stored.append(pipeline.accept(case, stem + "-report.txt", text.encode(), source={**src, "title": title(url, label, "capture report: followers, posts, tags", today),
                      "ref": f"read from the signed-in page {now}" + ("" if not wacz else "; recorded in the .wacz filed with it") + ("; no .wacz (the extension recording was not made): the page text only" if not wacz else "")}))
        results = pipeline.run_all(case, root, log=lambda m: None)
        for s in stored:
            r = next((x for x in results if x.get("file") == s), None)
            if r is None or r.get("status") == "failed":
                raise ValueError(f"filing {s} failed: {(r or {}).get('message', 'the dropbox is busy; it will be filed with the next run')}")
            if r.get("ev_id") and r["ev_id"] not in ev_ids:
                ev_ids.append(r["ev_id"])
        report_ev = ev_ids[-1]
        diff(con, page_key, h, cap_id, today)                # now record what this capture held
        con.execute("INSERT INTO web_captures(id,url,final_url,entity_id,ev_id,status,warning,note,text_sha,captured) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (cap_id, url, h.get("url") or url, entity_id, ev_ids[0], "filed", "" if wacz else "no .wacz: page text only", ("full capture" if not last else f"changes since {last['date']}") + f"; {' '.join(ev_ids)}",
                     hashlib.sha256(text.encode()).hexdigest(), now))
        if entity_id:
            store.add_fact(con, entity_id, "captured_page", url, note=f"captured {today} signed in ({', '.join(ev_ids)}): {len(new['people'])} new people, {len(new['posts'])} new posts" + (f" since {last['date']}" if last else ""),
                           date=today, evidence=ev_ids[0], tier="T3", record_ref=ev_ids[0], loaded_from="web-capture")
        con.commit()
        props, skipped = [], 0
        action = con.execute("SELECT id FROM actions WHERE ref=?", (task_ref,)).fetchone() if task_ref else None
        if entity_id and action:
            for kind, line, name, handle in cands:
                if kind.startswith("family:") and not name:
                    continue
                m = [x for x in entity_match.find(con, name or "", types=("Person", "Business", "Social"), limit=2) if x["score"] >= 0.9 and x["id"] != entity_id]
                if not m or (len(m) == 2 and m[1]["score"] >= m[0]["score"]):                     # no match, or two records tie: left for a person
                    continue
                if kind.startswith("family:"):
                    label_k = f"Family: {kind.split(':')[1]} (stated in a post)"
                elif kind == "tag":
                    label_k = "Tagged in a post by"
                else:
                    label_k = {"follower": "Followed by", "following": "Follows", "friend": "Friends with"}[kind]
                quote = re.sub(r"\s+", " ", line)[:500]
                props.append({"type": "link", "from": entity_id, "to": m[0]["id"], "kind": label_k, "confidence": "medium", "evidence": report_ev, "quote": quote})
            out = {"applied": 0, "proposed": 0, "skipped": 0}
            for i in range(0, len(props), 20):
                r = enrich.process(con, action[0], props[i:i + 20], cfg={"auto_apply": "never", "fields": enrich.ALLOWED_FIELDS}, actor=actor or "social-capture")
                for k in out: out[k] += r[k]
            con.execute("UPDATE actions SET source_evidence=? WHERE id=?", ("; ".join(ev_ids), action[0]))
            con.commit()
            skipped = out["skipped"]; made = out["proposed"]
        else:
            made = 0
        return {"ev_ids": ev_ids, "report_ev": report_ev, "first_capture": not last, "since": last["date"] if last else "", "new_people": len(new["people"]), "new_posts": len(new["posts"]),
                "candidates": len(cands), "proposed_links": made, "skipped": skipped, "wacz": bool(wacz),
                "summary": f"{label}: filed {', '.join(ev_ids)} ({'full capture' if not last else 'changes since ' + last['date']}): {len(new['people'])} new people, {len(new['posts'])} new posts, {made} links proposed for review"
                           + ("" if entity_id and action else ("; no links proposed (give --entity and --task)" if cands else ""))}
    finally:
        con.close()


def ingest_wacz(case_dir, url, wacz, entity_id="", task_ref="", connectors_root=None, when=None, how="a Browsertrix Crawler capture with a saved login"):
    """File a .wacz the browser service captured (datastore/browsersvc.py): evidence with the capture date, the web_captures row, the captured_page fact. The page text is
    searched and processed like any evidence; the CAP task (if any) is pointed at it and put back in the AI pass's queue, which reads the text for followers, tags, friends
    and family statements and proposes links. Returns {ev_id, since, summary}."""
    from runner import pipeline
    from . import browsersvc
    problem = _wacz_ok(wacz)
    if problem:
        raise ValueError(f"{wacz} {problem}")
    case = Path(case_dir)
    root = Path(connectors_root) if connectors_root else Path(__file__).resolve().parents[1] / "connectors"
    now = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    from . import accountchrome
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="prt-wacz-")
    wacz = Path(shutil.copy2(wacz, Path(tmpdir) / Path(wacz).name))     # work on a copy: a .wacz handed in from elsewhere is never changed
    browsersvc.scrub_wacz(wacz, url)                                    # idempotent: crawl() already did it; a .wacz from elsewhere gets it here
    left = accountchrome.leaks(browsersvc.wacz_text(wacz))
    warn = ("the page text may still hold the signed-in account's own activity (" + ", ".join(left) + "): check it before sharing; keep the .wacz internal") if left else ""
    hard = accountchrome.hard_leaks(browsersvc.wacz_text(wacz))
    hold = ("the page text may still hold the signed-in account's own chats or notifications (" + ", ".join(hard) + "), whose names are not the page's") if hard else ""
    con = store.connect(case / "datastore" / "case.db")
    try:
        last = last_capture(con, url)
        label = con.execute("SELECT name FROM entities WHERE id=?", (entity_id,)).fetchone() if entity_id else None
        label = label[0] if label else url
        stored = pipeline.accept(case, f"social-{slug(url)}-{now[:10].replace('-', '')}.wacz", Path(wacz).read_bytes(), source={
            "connector": "tool-browser-crawl", "url": url, "captured": now, "title": title(url, label, "full capture", now[:10]),
            "ref": f"{how}, {now}; " + ("first capture" if not last else f"previous capture {last['date']} ({last['ev_id']})"), **({"hold_names": hold} if hold else {})})
        res = next((r for r in pipeline.run_all(case, root, log=lambda m: None) if r.get("file") == stored), None)
        if res is None or res.get("status") == "failed":
            raise ValueError(f"filing the capture failed: {(res or {}).get('message', 'the dropbox is busy; the file waits in the inbox')}")
        ev = res.get("ev_id") or ""
        con.execute("INSERT INTO web_captures(id,url,final_url,entity_id,ev_id,status,warning,note,text_sha,captured) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (store.new_id(), url, url, entity_id, ev, "duplicate" if res["status"] == "duplicate" else "filed", warn, how + ("; first capture" if not last else f"; since {last['date']}"), "", now))
        if entity_id and ev:
            store.add_fact(con, entity_id, "captured_page", url, note=f"captured {now[:10]} signed in ({ev})" + (f", since {last['date']}" if last else ""), date=now[:10], evidence=ev, tier="T3", record_ref=ev, loaded_from="web-capture")
        if ev and res["status"] != "duplicate":
            # one review per capture: the evidence item's own DOC review reads the page (it carries the social-capture plan); the CAP task only asked for the capture, so it closes
            from . import aiqueue, triage
            aiqueue.add_task(con, f"Review {ev} for findings, facts and connections: {title(url, label, 'full capture', now[:10])[:120]}", aiqueue.DOC_NEXT,
                             subject_entity_id=entity_id or None, source_evidence=ev, ref=f"DOC-{ev}")
        if task_ref and ev:
            row = con.execute("SELECT id FROM actions WHERE ref=? AND status!='complete'", (task_ref,)).fetchone()
            if row:
                con.execute("UPDATE actions SET source_evidence=?, status='complete', ai_state='done', closed_date=?, status_text=?, next_step='', updated=? WHERE id=?",
                            (ev, store.today(), f"Captured as {ev}; the page is reviewed under DOC-{ev}", store.today(), row[0]))
                from . import triage
                triage.log(con, row[0], f"Closed: the page was captured as {ev}; its review is DOC-{ev}", "browser-service")
        con.commit()
        return {"ev_id": ev, "since": last["date"] if last else "", "warning": warn,
                "summary": f"captured {url} as {ev} ({how})" + (f"; changes since {last['date']} are in the new capture" if last else "") + (f". WARNING: {warn}" if warn else "")}
    finally:
        con.close()
        shutil.rmtree(tmpdir, ignore_errors=True)
