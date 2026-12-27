"""Capture a web page or social media page as evidence and hand it to the normal processing. Standard library only (a headless browser is used when one is installed).

    capture.run(case_dir, url, entity_id="", title="")

One workflow, whoever starts it (the Capture button on the Documents page, the Web capture block on a person, business or social account, the connectors page, or a
saved connector config on a schedule):
  1. check the address        http or https only, and the host must be on the public internet (a page on this machine or a private network is refused)
  2. read the page            what the server sends: status, final address after redirects, content type, the page itself (at most 8 MB)
  3. has it changed?          a fingerprint of the page's visible text is compared with the last capture of the same address; an unchanged page records a check and files nothing
  4. keep a readable copy     a PDF printed by a headless browser (Chrome or Chromium: it runs the page's scripts, so a page built in the browser is captured as seen). With no
                              browser, the page as the server sent it (HTML). A file that is not a web page (a PDF, an image) is kept as it is
  5. process it               the copy goes into the dropbox with its source address and capture time, and through the same pipeline as an upload: hashed (an identical
                              file is not stored twice), text extracted, people and businesses it names noted, a task opened for review
  6. tie it to a record       when started from a person, business or social account, a captured_page fact (address, date, evidence item) is added to it
Every attempt is one row in web_captures (address, record, evidence item, status: filed, unchanged, duplicate, queued, rejected, failed). A page that cannot be rendered
fully (empty, a login or sign-up form, a script or browser check, an HTTP error) is REJECTED, not filed: the note says "could not be captured programmatically" and the
warning says why; use a manual capture while logged in for those.
A scheduled run of the same workflow is a page monitor: it only files something when the page's text changed.
A RECORDING's page (a YouTube video, short or ended live stream, a Vimeo video) is not printed: the recording itself is downloaded by the video-capture connector
(yt-dlp, no login or cookies), put in the dropbox with its page, title, channel and upload date, transcribed on this machine and filed as a recording."""
import datetime as dt, hashlib, ipaddress, json, os, re, shutil, socket, subprocess, tempfile, urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser
from pathlib import Path
from . import store

UA = "Mozilla/5.0 (compatible; public-records-toolkit page capture; +https://github.com/BehymerTech/public-records-toolkit)"
MAX_BYTES = 8 * 1024 * 1024
REJECTED = "could not be captured programmatically"
SIGNS = ("log in", "sign in", "forgot password", "forgot your password", "forgotten password", "email or phone", "create new account", "create an account", "sign up", "password", "enable javascript", "checking your browser", "security verification", "not a bot")
WALL = re.compile(r"(log ?in|sign ?in|sign up|create an account|join )[^.\n]{0,40}(to|for) (continue|see|view|access)|you must (log|sign) in|enable javascript|checking your browser|performing security verification|verif(?:y|ies|ying) (?:that )?you are (?:not a bot|(?:a )?human)|just a moment\.\.\.", re.I)
EXT = {"text/html": ".html", "application/xhtml+xml": ".html", "application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "text/plain": ".txt", "application/json": ".json"}

def check_url(url, allow_private=None):
    """The address cleaned up, or ValueError saying why it is refused."""
    u = urllib.parse.urlparse(str(url or "").strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("give a full web address starting with http:// or https://")
    if u.username or u.password:
        raise ValueError("an address with a user name or password in it is not captured")
    if allow_private is None:
        allow_private = os.environ.get("WEB_CAPTURE_ALLOW_PRIVATE") == "1"
    if not allow_private:
        try:
            infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        except OSError:
            raise ValueError(f"{u.hostname} could not be found")
        for i in infos:
            ip = ipaddress.ip_address(i[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
                raise ValueError("that address is on this machine or a private network, not the public internet: it is not captured")
    return urllib.parse.urlunparse(u._replace(fragment=""))

def fetch(url, opener=None):
    """{status, final_url, content_type, body, error} for a GET. An HTTP error status still returns its body (a 404 page is a record too)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.5"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=45) as r:
            body = r.read(MAX_BYTES + 1)
            return {"status": getattr(r, "status", 200), "final_url": r.geturl(), "content_type": (r.headers.get_content_type() or "").lower(), "body": body[:MAX_BYTES], "truncated": len(body) > MAX_BYTES, "error": ""}
    except urllib.error.HTTPError as e:
        try:
            return {"status": e.code, "final_url": url, "content_type": (e.headers.get_content_type() or "").lower() if e.headers else "", "body": e.read(MAX_BYTES), "truncated": False, "error": f"HTTP {e.code}"}
        finally:
            e.close()
    except Exception as e:
        return {"status": 0, "final_url": url, "content_type": "", "body": b"", "truncated": False, "error": str(e)[:200]}

class _Plain(HTMLParser):
    def __init__(self):
        super().__init__(); self.out, self.skip, self.title, self.in_title = [], 0, "", False
    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style", "noscript", "template")
        self.in_title = tag == "title"
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table"):
            self.out.append("\n")
        if tag == "meta":
            a = dict(attrs)
            if a.get("property") in ("og:title", "og:description") and a.get("content"):
                self.out.append(f"\n{a['content']}\n")
    def handle_endtag(self, tag):
        self.skip -= (tag in ("script", "style", "noscript", "template")) and self.skip > 0
        if tag == "title":
            self.in_title = False
    def handle_data(self, d):
        if self.in_title:
            self.title += d
        if not self.skip:
            self.out.append(d)

def visible_text(html):
    """(title, visible text) of an HTML page: no scripts or styles; the page's own description (og:title, og:description) included because social pages hide the rest."""
    p = _Plain()
    try:
        p.feed(html if isinstance(html, str) else html.decode("utf-8", "replace"))
    except Exception:
        pass
    return re.sub(r"\s+", " ", p.title).strip(), re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", "".join(p.out))).strip()

# What a server, a CDN or a bot check says instead of the page. Only short texts are judged (a real document that mentions "404" is long).
ERROR_PAGE = re.compile(r"http error \d{3}|\b(400 bad request|401 unauthori[sz]ed|403 forbidden|404 not found|405 method not allowed|408 request time-?out|410 gone|429 too many requests"
                        r"|500 internal server error|502 bad gateway|503 service (temporarily )?unavailable|504 gateway time-?out)\b|^\s*(forbidden|not found|access denied|bad gateway|service unavailable)\s*$"
                        r"|access denied[^.\n]{0,80}(permission|reference #)|you don'?t have permission to access|the requested url was rejected|request unsuccessful\. incapsula"
                        r"|attention required!? \| cloudflare|error 10\d\d|just a moment\.\.\.|checking (if the site connection is secure|your browser)|verify(ing)? you are (a )?human"
                        r"|ddos protection by|request blocked|too many requests|rate limit(ed)? exceeded|this site can.t be reached|page (not found|could not be found)|the page you (are looking for|requested) (does not|doesn.t|could not)",
                        re.I | re.M)
ERROR_MAX = 1500

def error_page_reason(text):
    """'' when the text is a real page or document; otherwise why it is an error page (HTTP 403/404/429/5xx, an access-denied or rate-limit notice,
    a Cloudflare or other bot check). Only texts under ERROR_MAX characters are judged, so a long document that mentions an error is kept."""
    t = re.sub(r"[ \t]+", " ", text or "").strip()
    if not t or len(t) > ERROR_MAX:
        return ""
    m = ERROR_PAGE.search(t)
    return f"it is an error page, not the document (\"{m.group(0).strip()[:60]}\")" if m else ""

def wall_reason(text, html="", status=200, check_length=True):
    """Why a page is not worth filing, or ''. A page that is empty, that is a login or sign-up form (a password box, or several of the words a login page uses), that
    asks for JavaScript or a browser check, or that the site answered with an error, shows nothing about the subject: it is rejected, not filed."""
    if status >= 400:
        return f"the site answered HTTP {status}"
    err = error_page_reason(text)
    if err:                                                   # a 200 answer that is really an error or a bot check
        return f"the site sent {err[6:]}"
    low = (text or "")[:3000].lower()
    if check_length and len(text or "") < 400:
        return "the page is empty or nearly empty"
    if WALL.search(low):
        return "the page asks the visitor to log in, enable scripts or pass a browser check"
    hits = [s for s in SIGNS if s in low]
    if len(hits) >= 3 or (re.search(r"type=[\"']?password", html or "", re.I) and ("log in" in low or "sign in" in low)):
        return "the page is a login or sign-up form (" + ", ".join(hits[:4]) + ")"
    return ""

def pdf_text(data):
    """The text layer of a PDF held in memory (pdftotext), or '' when the tool is missing."""
    exe = shutil.which("pdftotext")
    if not exe:
        return ""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "p.pdf"; f.write_bytes(data)
        try:
            return subprocess.run([exe, "-layout", str(f), "-"], capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

def fingerprint(text):
    """What 'the page changed' means: its visible words, ignoring spacing and case."""
    return hashlib.sha256(" ".join(re.findall(r"\w+", text.lower())).encode()).hexdigest()

def browser():
    """Path to a headless-capable Chrome or Chromium (WEB_CAPTURE_BROWSER overrides), or ''."""
    for c in filter(None, [os.environ.get("WEB_CAPTURE_BROWSER"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"]):
        p = shutil.which(c)
        if p:
            return p
    return ""

def render_pdf(url, out, exe=None, timeout=90):
    """Print the page to a PDF with a headless browser, after its scripts have run. True when a non-empty PDF was written."""
    exe = exe or browser()
    if not exe:
        return False
    with tempfile.TemporaryDirectory() as prof:
        try:
            subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", f"--user-data-dir={prof}", "--virtual-time-budget=10000", "--no-pdf-header-footer",
                            f"--print-to-pdf={out}", url], capture_output=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
    p = Path(out)
    return p.exists() and p.stat().st_size > 1000 and p.read_bytes()[:4] == b"%PDF"

def _slug(url):
    u = urllib.parse.urlparse(url)
    return re.sub(r"[^a-z0-9]+", "-", (u.hostname + u.path).lower()).strip("-")[:60] or "page"

def history(con, url="", entity_id="", limit=30):
    q, a = "SELECT id, url, final_url, entity_id, ev_id, status, warning, note, captured FROM web_captures WHERE 1=1", []
    if url:
        q += " AND url=?"; a.append(url)
    if entity_id:
        q += " AND entity_id=?"; a.append(entity_id)
    return [dict(zip(("id", "url", "final_url", "entity_id", "ev_id", "status", "warning", "note", "captured"), r)) for r in con.execute(q + " ORDER BY captured DESC, rowid DESC LIMIT ?", a + [limit])]

# Captures in progress, shown on Collect and the record page like files moving through the dropbox. One small file per capture under
# <case>/runs/captures-active, so a capture started anywhere (the page, a schedule, the AI pass) shows; a file left by a process that died is ignored and removed.
def _active_dir(case):
    return Path(case) / "runs" / "captures-active"

def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False

class Progress:
    """Marks one capture as in progress until it ends; `stage` says what it is doing now."""
    def __init__(self, case, url, entity_id=""):
        self.path = _active_dir(case) / f"{os.getpid()}-{store.new_id()}.json"
        self.row = {"url": url, "entity_id": entity_id, "pid": os.getpid(), "started": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "stage": "starting"}
        self.stage("loading the page")

    def stage(self, text):
        self.row["stage"] = text
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.row))
            tmp.replace(self.path)
        except OSError:
            pass

    def done(self):
        try:
            self.path.unlink()
        except OSError:
            pass

def active(case, entity_id=""):
    """The captures running now, oldest first: {url, entity_id, started, stage}."""
    out = []
    for p in sorted(_active_dir(case).glob("*.json")) if _active_dir(case).exists() else []:
        try:
            row = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if not _alive(row.get("pid")):
            p.unlink(missing_ok=True)
            continue
        if entity_id and row.get("entity_id") != entity_id:
            continue
        out.append({k: row.get(k, "") for k in ("url", "entity_id", "started", "stage")})
    return sorted(out, key=lambda r: r["started"])

RECORDING = re.compile(r"^https?://(?:(?:www\.|m\.|music\.)?youtube\.com/(?:watch\?\S*\bv=[\w-]+|(?:shorts|live|embed)/[\w-]+)|youtu\.be/[\w-]+|(?:www\.)?vimeo\.com/(?:video/)?\d+|player\.vimeo\.com/video/\d+)", re.I)

def recording_page(url):
    """True for the page of one recording (a YouTube video, short or live stream, a Vimeo video): the recording is saved, not a picture of its page."""
    return bool(RECORDING.match(str(url or "").strip()))

def fetch_recording(case, url, root):
    """Download one recording into the case's dropbox inbox with the video-capture connector (yt-dlp; no login, no cookies). Returns {file, url, summary};
    ValueError says why it could not be saved (yt-dlp missing, a playlist, a stream still live, too long, private)."""
    import sys
    script = Path(root) / "tools" / "video-capture" / "fetch.py"
    try:
        p = subprocess.run([sys.executable, str(script)], input=json.dumps({"case_dir": str(case), "url": url}), capture_output=True, text=True, timeout=7200, cwd=str(script.parent))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(f"the download did not finish: {e}")
    if p.returncode != 0:
        raise ValueError((p.stderr.strip().splitlines() or ["the download failed"])[-1][:300])
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise ValueError("the download gave no result")

def social_first(url):
    """The platform name for a site known to need a login (Facebook, Instagram, LinkedIn, X, TikTok ...), else ''."""
    from . import socialcap as social
    return social.platform(url) if social.platform(url) not in ("", "Reddit", "Pinterest") else ""

def run(case_dir, url, entity_id="", title="", connectors_root=None, render="auto", allow_private=None, opener=None, pdf=None, actor="", video=None):
    """Capture one page. Returns {status, ev_id, warning, summary, ...}; raises ValueError for an address that is refused. `render`: auto (browser if there is one),
    html (the page as sent). `opener`/`pdf`/`video` replace the network, the browser and the recording download (tests)."""
    from runner import pipeline
    case = Path(case_dir)
    url = check_url(url, allow_private)
    root = Path(connectors_root) if connectors_root else Path(__file__).resolve().parents[1] / "connectors"
    con = store.connect(case / "datastore" / "case.db")
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    progress = Progress(case, url, entity_id)
    def record(status, **kw):
        con.execute("INSERT INTO web_captures(id,url,final_url,entity_id,ev_id,status,warning,note,text_sha,captured) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (store.new_id(), url, kw.get("final_url", url), entity_id, kw.get("ev_id", ""), status, kw.get("warning", ""), kw.get("note", ""), kw.get("sha", ""), now))
        con.commit()
        return {"status": status, **kw}
    def rejected(final, why, status):
        """Nothing is filed. A page that is down to a login is handed to the AI pass (Triage task CAP-n, the social-capture skill) for a full capture in a signed-in browser."""
        from . import socialcap as social
        if not social.needs_login(url, why, status):
            return record("rejected", final_url=final, note=REJECTED, warning=why, summary=f"{url}: {REJECTED} ({why}). Nothing was filed. Capture it by hand while logged in, or upload a saved copy")
        # a saved login captures it now; a Triage task (CAP-n) is opened only when that cannot happen, because then a person has something to do
        done, problem = browser_capture()
        if done:
            return done
        hand = social.queue_capture(con, url, why + (f"; the browser service could not capture it: {problem}" if problem else ""), entity_id or None)
        r = record("rejected", final_url=final, note=REJECTED, warning=why, summary=f"{url}: {REJECTED} ({why}). Nothing was filed"
                   + (f". The browser service could not capture it: {problem}" if problem else ". No saved login for this site (Collect > Browser capture)")
                   + f". Triage task {hand['ref']} ({'new' if hand['new'] else 'already open'}) holds it until the page can be captured")
        r["task"] = hand["ref"]
        return r
    def browser_capture():
        """When the browser service holds a saved login for this site, capture the page with it now (the full .wacz). Returns (result, problem)."""
        from . import browsersvc, socialcap
        try:
            if not browsersvc.ready(case, url):
                return None, ""
            pages = 1 + len(browsersvc.companion_pages(url))
            rec = f"recording with the saved {socialcap.platform(url) or 'site'} login (browser service"
            progress.stage(rec + (f", {pages} pages" if pages > 1 else "") + ")")
            wacz = browsersvc.crawl(case, browsersvc.profile_for(case, url), url,
                                    on_progress=lambda done, found: progress.stage(f"{rec}, {done} of {max(found, done, pages)} pages done)"))
            progress.stage("filing the recording and its text")
            open_task = socialcap.open_task(con, url) or ""
            f = socialcap.ingest_wacz(case, url, wacz, entity_id=entity_id, task_ref=open_task, connectors_root=root)
            if browsersvc.signed_out(browsersvc.wacz_text(wacz)):
                browsersvc.note_signed_out(case, browsersvc.profile_for(case, url))
                f["warning"] = "; ".join(x for x in (f.get("warning", ""), "captured signed out: the saved login has expired, so this holds only what the public sees. Sign in again on Collect > Browser capture, then capture the page again") if x)
            return {"status": "filed", "ev_id": f["ev_id"], "task": open_task, "warning": f.get("warning", ""),
                    "summary": f"{url}: captured with the browser service's saved login: {f['summary']}. Its review is DOC-{f['ev_id']}"}, ""
        except (ValueError, OSError) as e:
            return None, str(e)
    def recording():
        """A recording's page: download the recording, let the dropbox transcribe and file it, and tie it to the record."""
        progress.stage("downloading the recording")
        pipeline.ensure_default(case)                                  # the dropbox and its standard pipeline exist before the recording lands in the inbox
        try:
            got = (video or fetch_recording)(case, url, root)
        except ValueError as e:
            return record("failed", note=str(e), summary=f"{url}: the recording could not be saved: {e}")
        final = got.get("url") or url
        progress.stage("transcribing and filing the recording")
        results = pipeline.run_all(case, root, log=lambda m: None)
        res = next((r for r in results if r.get("file") == got.get("file")), None)
        how = "the recording, downloaded with yt-dlp and transcribed on this machine"
        if res is None:
            return record("queued", final_url=final, note=how, summary=f"{url}: the recording is in the dropbox inbox; it will be transcribed and filed when the dropbox is free")
        ev_id = res.get("ev_id") or ""
        if res["status"] == "failed":
            why = res.get("error") or res.get("message") or "no details"
            return record("failed", final_url=final, note=why, summary=f"{url}: the recording was downloaded but processing failed: {why}")
        status = "duplicate" if res["status"] == "duplicate" else "filed"
        if entity_id and ev_id:
            store.add_fact(con, entity_id, "captured_page", final, note="the same recording was already filed" if status == "duplicate" else f"recording saved {now[:10]}",
                           date=now[:10], evidence=ev_id, tier="T3", record_ref=ev_id, loaded_from="web-capture")
        return record(status, final_url=final, ev_id=ev_id, note=how,
                      summary=f"{url}: {'the same recording is already filed as ' + ev_id if status == 'duplicate' else 'recording filed as ' + ev_id} ({how})")
    try:
        if entity_id and not con.execute("SELECT 1 FROM entities WHERE id=?", (entity_id,)).fetchone():
            raise ValueError("no such record to tie the capture to")
        if recording_page(url):                                        # a video's page: the recording is what is worth keeping, so it is downloaded and transcribed
            return recording()
        if social_first(url):                                          # a site that shows nothing without a login: no plain request is made
            return rejected(url, "the site shows nothing without a login (" + social_first(url) + ")", 200)
        got = fetch(url, opener)
        if got["status"] == 0 or (not got["body"] and got["status"] not in (200, 204)):
            return record("failed", note=got["error"] or "no answer", summary=f"could not capture {url}: {got['error'] or 'no answer'}")
        final = got["final_url"]
        is_html = got["content_type"] in ("text/html", "application/xhtml+xml", "")
        ptitle, text = visible_text(got["body"]) if is_html else ("", "")
        warn = ""
        why = wall_reason(text, got["body"].decode("utf-8", "replace") if is_html else "", got["status"]) if (is_html or got["status"] >= 400) else ""
        if why:
            return rejected(final, why, got["status"])
        if got["truncated"]:
            warn = (warn + "; the page is larger than 8 MB and was cut off").strip("; ")
        sha = fingerprint(text) if is_html else hashlib.sha256(got["body"]).hexdigest()
        prev = con.execute("SELECT ev_id FROM web_captures WHERE url=? AND text_sha=? AND status IN ('filed','unchanged','duplicate') AND ev_id!='' ORDER BY captured DESC, rowid DESC LIMIT 1", (url, sha)).fetchone()
        last = con.execute("SELECT text_sha FROM web_captures WHERE url=? AND status IN ('filed','unchanged','duplicate') ORDER BY captured DESC, rowid DESC LIMIT 1", (url,)).fetchone()
        if prev and last and last[0] == sha:
            if entity_id:
                store.add_fact(con, entity_id, "captured_page", final, note=f"checked {now[:10]}: unchanged since the capture in {prev[0]}", date=now[:10], evidence=prev[0], tier="T3", record_ref=prev[0], loaded_from="web-capture")
            return record("unchanged", final_url=final, ev_id=prev[0], sha=sha, warning=warn, summary=f"{url}: unchanged since the last capture ({prev[0]}); nothing new filed")
        stem = f"web-{_slug(final)}-{now[:10].replace('-', '')}"
        data, ext = got["body"], EXT.get(got["content_type"], ".html" if is_html else ".bin")
        how = "the page as the server sent it"
        if is_html and render != "html":
            progress.stage("printing the page in a headless browser")
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "page.pdf"
                if (pdf or render_pdf)(final, str(out)):
                    data, ext, how = out.read_bytes(), ".pdf", "a PDF printed by a headless browser after the page's scripts ran"
                    rendered = pdf_text(data)
                    why = wall_reason(rendered, "", 200, check_length=False) if rendered.strip() else ""
                    if why:                                              # the scripts ran and what the visitor sees is a login form
                        return rejected(final, why, 200)
        if ext == ".bin":
            return record("failed", final_url=final, note=f"content type {got['content_type']!r} is not one that can be filed", summary=f"{url}: a {got['content_type']} file cannot be filed here")
        progress.stage("filing")
        ref = f"captured {now} by {actor or 'the web-capture workflow'}; HTTP {got['status']}; kept as {how}" + (f"; requested {url}" if final != url else "")
        stored = pipeline.accept(case, stem + ext, data, source={"connector": "tool-web-capture", "title": title or ptitle or final, "url": final, "ref": ref, "captured": now})
        results = pipeline.run_all(case, root, log=lambda m: None)
        res = next((r for r in results if r.get("file") == stored), None)
        if res is None:                                                   # the dropbox is busy with another file: ours waits in the inbox and is processed with the next run
            return record("queued", final_url=final, sha=sha, warning=warn, note=how, summary=f"{url}: saved to the dropbox inbox; it will be processed when the dropbox is free")
        ev_id = res.get("ev_id") or ""
        if res["status"] == "failed":
            return record("failed", final_url=final, note=res.get("message", ""), summary=f"{url}: captured but processing failed: {res.get('message', '')}", warning=warn)
        status = "duplicate" if res["status"] == "duplicate" else "filed"
        if entity_id and ev_id:
            store.add_fact(con, entity_id, "captured_page", final, note=("identical to an earlier capture" if status == "duplicate" else f"captured {now[:10]}") + (f" (warning: {warn})" if warn else ""),
                           date=now[:10], evidence=ev_id, tier="T3", record_ref=ev_id, loaded_from="web-capture")
        return record(status, final_url=final, ev_id=ev_id, sha=sha, warning=warn, note=how,
                      summary=f"{url}: {'identical file already filed as ' + ev_id if status == 'duplicate' else 'filed as ' + ev_id} ({how})" + (f". Warning: {warn}" if warn else ""))
    finally:
        progress.done()
        con.close()
