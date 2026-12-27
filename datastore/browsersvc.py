"""The browser service: a Browsertrix Crawler container (docker/browsertrix/Dockerfile) that saves a login once and then captures pages that need it, unattended. Standard library only.

Managed from Collect > Browser capture (ui/api/browser.py); nothing here needs a terminal. What it does:
  status / settings       Docker present and running, the image built, saved logins, the sign-in session now open
  build                   builds the image from docker/browsertrix/Dockerfile (in the background, logged)
  login_start/save/stop   opens a browser inside the container where the investigator signs in to a site (shown in the toolkit page), then saves the login as a profile
  crawl                   one page, scrolled, with its text, as a .wacz, using a saved login; test_login does it for a quick check that the saved login still works
  ready / profile_for     whether a page's site has a saved login and the service can run (used by the web capture workflow)
Saved logins and crawls live in `home` (default ~/.local/share/public-records-toolkit/browser), outside the case folder: a login is a credential and must not travel with a case.
Every docker command and its output is appended to <case>/runs/browser-service.log (Settings > Logs). Setting `local_only`: true publishes the sign-in browser on 127.0.0.1 only;
false on every network interface (the crawler puts no password on it: it closes by itself after `profile_minutes`)."""
import datetime as dt, json, os, re, shutil, subprocess, threading, time, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "docker" / "browsertrix" / "Dockerfile"
CONTAINER = "prt-browser-login"
DEFAULTS = {"local_only": True, "image": "prt-browsertrix", "home": "", "profile_minutes": 20, "behavior_timeout": 900, "page_load": 60, "timeout": 1500, "port": 9223, "vnc_port": 6080}
LOG_MAX = 2_000_000
_LOCK = threading.Lock()
BUILD = {"state": "idle", "started": "", "message": ""}

def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def run_cmd(args, timeout=60, stream=None):
    """Run a command, return (code, output). `stream(line)` receives each output line as it arrives. Replaced in tests."""
    try:
        if stream is None:
            p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
            return p.returncode, (p.stdout + p.stderr)
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        out, end = [], time.time() + timeout
        for line in p.stdout:
            out.append(line); stream(line.rstrip("\n"))
            if time.time() > end:
                p.kill(); out.append("timed out"); break
        return p.wait(), "".join(out)
    except FileNotFoundError:
        return 127, "docker is not installed"
    except subprocess.TimeoutExpired:
        return 124, "timed out"

def settings_path(case):
    return Path(case) / "config" / "state" / "browser-service.json"

def settings(case):
    s = dict(DEFAULTS)
    try:
        s.update({k: v for k, v in json.loads(settings_path(case).read_text()).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if not s["home"]:
        s["home"] = str(Path.home() / ".local" / "share" / "public-records-toolkit" / "browser")
    return s

def set_settings(case, **kw):
    s = settings(case)
    for k, v in kw.items():
        if k not in DEFAULTS:
            continue
        if k == "local_only":
            v = bool(v)
        elif k in ("profile_minutes", "behavior_timeout", "page_load", "timeout", "port", "vnc_port"):
            v = int(v)
            if v < 1 or (k.endswith("port") and v > 65535):
                raise ValueError(f"{k} is out of range")
        elif k == "image" and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,100}", str(v)):
            raise ValueError("the image name is not valid")
        elif k == "home":
            v = str(v).strip()
        s[k] = v
    p = settings_path(case); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: s[k] for k in DEFAULTS}, indent=1))
    return s

def log_path(case):
    return Path(case) / "runs" / "browser-service.log"

def log(case, line):
    p = log_path(case)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and p.stat().st_size > LOG_MAX:                   # keep the last half
        t = p.read_text(errors="replace"); p.write_text(t[len(t) // 2:])
    with open(p, "a") as f:
        f.write(f"{now()} {line}\n")

def read_log(case, lines=300):
    p = log_path(case)
    return "\n".join(p.read_text(errors="replace").splitlines()[-lines:]) if p.exists() else ""

def docker_state(case):
    """{installed, running, image, problem}: what has to be done before the service can be used."""
    s = settings(case)
    if not shutil.which("docker"):
        return {"installed": False, "running": False, "image": False, "problem": "Docker is not installed on this computer. Install Docker (https://docs.docker.com/engine/install/) and add this user to the docker group."}
    code, out = run_cmd(["docker", "info", "--format", "{{.ServerVersion}}"], 15)
    if code != 0:
        return {"installed": True, "running": False, "image": False, "problem": "Docker is installed but not reachable: " + (out.strip().splitlines() or ["no answer"])[-1][:200] + " (is the service running, and is this user in the docker group?)"}
    code, _ = run_cmd(["docker", "image", "inspect", s["image"]], 15)
    return {"installed": True, "running": True, "image": code == 0, "problem": "" if code == 0 else "The browser image has not been built yet."}

def build(case):
    """Build the image in the background. Returns {state}. One build at a time."""
    s = settings(case)
    with _LOCK:
        if BUILD["state"] == "building":
            return dict(BUILD)
        BUILD.update(state="building", started=now(), message="")
    def work():
        log(case, f"build: docker build -t {s['image']} -f {DOCKERFILE}")
        code, out = run_cmd(["docker", "build", "-t", s["image"], "-f", str(DOCKERFILE), str(DOCKERFILE.parent)], 1800, stream=lambda l: log(case, "build: " + l))
        BUILD.update(state="done" if code == 0 else "failed", message="" if code == 0 else (out.strip().splitlines() or [""])[-1][:300])
        log(case, f"build: {'finished' if code == 0 else 'FAILED'}")
    threading.Thread(target=work, daemon=True).start()
    return dict(BUILD)

def profile_dir(case, create=False):
    d = Path(settings(case)["home"]) / "profiles"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d

def safe_name(name):
    n = re.sub(r"[^a-z0-9_-]+", "-", str(name or "").lower()).strip("-")[:40]
    if not n:
        raise ValueError("give the login a name (for example facebook)")
    return n

def profiles(case):
    out = []
    for p in sorted(profile_dir(case).glob("*.tar.gz")):
        meta = {}
        try:
            meta = json.loads(p.with_name(p.name[:-7] + ".json").read_text())
        except (OSError, ValueError):
            pass
        out.append({"name": p.name[:-7], "saved": dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"), "size_mb": round(p.stat().st_size / 1e6, 1),
                    "url": meta.get("url", ""), "tested": meta.get("tested", ""), "works": meta.get("works")})
    return out

def delete_profile(case, name):
    n = safe_name(name)
    for suffix in (".tar.gz", ".json"):
        profile_dir(case).joinpath(n + suffix).unlink(missing_ok=True)
    log(case, f"login {n}: deleted")

def _meta(case, name, **kw):
    p = profile_dir(case, True) / f"{name}.json"
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        d = {}
    d.update(kw); p.write_text(json.dumps(d))

def _listening(port):
    """True when something accepts connections on this port on this machine (the sign-in browser takes a few seconds to start)."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
            return True
    except OSError:
        return False

def login_container(case):
    """{running, started, minutes_left} for the sign-in session."""
    code, out = run_cmd(["docker", "inspect", "-f", "{{.State.Running}}|{{.State.StartedAt}}", CONTAINER], 10)
    if code != 0 or not out.startswith("true"):
        return {"running": False}
    started = out.strip().split("|", 1)[1][:19]
    try:
        age = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.datetime.strptime(started, "%Y-%m-%dT%H:%M:%S")).total_seconds() / 60
    except ValueError:
        age = 0
    return {"running": True, "started": started, "minutes_left": max(0, int(settings(case)["profile_minutes"] - age)), "ready": _listening(settings(case)["port"]) and _listening(settings(case)["vnc_port"])}

def login_start(case, name, url, uid=None, gid=None):
    """Open the sign-in browser for `name` at `url`. Returns the ports the page should show."""
    from . import capture
    n = safe_name(name); url = capture.check_url(url, allow_private=False)
    st = docker_state(case)
    if st["problem"]:
        raise ValueError(st["problem"])
    if login_container(case)["running"]:
        raise ValueError("a sign-in is already open: finish or stop it first")
    s = settings(case); bind = "127.0.0.1" if s["local_only"] else "0.0.0.0"
    home = Path(s["home"]); (home / "profiles").mkdir(parents=True, exist_ok=True); (home / "crawls").mkdir(parents=True, exist_ok=True)
    args = ["docker", "run", "-d", "--rm", "--name", CONTAINER, "--user", f"{os.getuid() if uid is None else uid}:{os.getgid() if gid is None else gid}", "-e", "HOME=/tmp",
            "-v", f"{home / 'profiles'}:/data/profiles", "-v", f"{home / 'crawls'}:/data", "-p", f"{bind}:{s['port']}:9223", "-p", f"{bind}:{s['vnc_port']}:6080", s["image"], "profile", n, url]
    code, out = run_cmd(args, 60)
    log(case, f"login {n}: start {url} ({'this machine only' if s['local_only'] else 'local network'}): " + out.strip()[-200:])
    if code != 0:
        raise ValueError("could not start the sign-in browser: " + (out.strip().splitlines() or [""])[-1][:300])
    _meta(case, n, url=url)
    threading.Thread(target=lambda: run_cmd(["docker", "logs", "-f", CONTAINER], 3 * 3600, stream=lambda l: log(case, f"login {n}: " + l[:300])), daemon=True).start()
    t = threading.Timer(s["profile_minutes"] * 60, lambda: login_stop(case, "time limit reached")); t.daemon = True; t.start()
    return {"port": s["port"], "vnc_port": s["vnc_port"], "local_only": s["local_only"], "name": n}

def login_save(case, port=None):
    """Tell the sign-in browser to save the login (what its Create Profile button does), wait for the container to finish."""
    s = settings(case)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port or s['port']}/createProfile", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=120) as r:
            r.read()
    except OSError as e:
        raise ValueError(f"the sign-in browser did not answer ({e}); it may have closed")
    for _ in range(30):
        if not login_container(case)["running"]:
            break
        time.sleep(1)
    log(case, "login: saved")
    return {"saved": True}

def login_stop(case, why="stopped"):
    code, out = run_cmd(["docker", "stop", "-t", "3", CONTAINER], 30)
    if code == 0:
        log(case, f"login: closed without saving ({why})")
    return {"stopped": code == 0}

def status(case):
    s = settings(case); d = docker_state(case)
    lc = login_container(case) if d["running"] else {"running": False}
    return {"settings": s, "docker": d, "build": dict(BUILD), "profiles": profiles(case), "login": lc, "service": "ready" if d["image"] and not d["problem"] else "setup needed"}

def platform_name(url):
    from . import socialcap
    return socialcap.platform(url).lower() or ""

def profile_for(case, url):
    """The saved login to use for this address (named for its site, e.g. facebook), or ''."""
    n = platform_name(url)
    if not n:
        return ""
    names = [p["name"] for p in profiles(case)]
    if n in names:
        return n
    words = lambda x: set(re.split(r"[^a-z0-9]+", x.lower()))           # a login named for the site in other words: x-twitter, facebook_work
    alt = {"x": {"x", "twitter"}}.get(n, {n})
    return next((x for x in sorted(names) if words(x) & alt), "")

def ready(case, url):
    d = docker_state(case)
    return bool(profile_for(case, url)) and d["installed"] and d["running"] and d["image"]

# How the crawler decides a page has loaded. Its default also waits for the network to go quiet, which a signed-in social site (LinkedIn,
# Facebook) never does: it keeps polling, so every capture used up the whole page-load allowance. "load" is the browser's own load event;
# the short pause after it lets the page's scripts draw the profile before the text is read and the scrolling starts.
WAIT_UNTIL, POST_LOAD_DELAY = "load", 5

# A LinkedIn profile shows only the first few jobs, schools and certifications; "Show all" opens a separate page for each, which lists them in
# full without scrolling (LinkedIn scrolls inside its own panel, which the crawler's scroller cannot move). A capture of a profile takes these
# pages too, in the same .wacz.
LINKEDIN_DETAILS = ("experience", "education", "volunteering-experiences", "certifications")
_LINKEDIN_PROFILE = re.compile(r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/([^/?#]+)/?(?:[?#].*)?$", re.I)

def companion_pages(url):
    """The extra pages a capture of `url` also takes: a LinkedIn profile's full-list pages (experience, education ...). [] for anything else,
    including a LinkedIn details page itself."""
    m = _LINKEDIN_PROFILE.match(url or "")
    if not m:
        return []
    base = f"https://www.linkedin.com/in/{m.group(1)}/"
    return [f"{base}details/{d}/" for d in LINKEDIN_DETAILS]

def crawl_options(page_load, behavior_timeout, timeout):
    """The crawler's options for one capture. Its --timeout (BT_TIMEOUT in the image) is the time ONE PAGE may take to load, not the whole run:
    `page_load` goes there, and `timeout` (the whole capture) is enforced with --timeLimit, so a slow page no longer holds a capture for 25 minutes."""
    env = ["-e", f"BT_BEHAVIOR_TIMEOUT={int(behavior_timeout)}", "-e", f"BT_TIMEOUT={int(page_load)}"]
    extra = ["--waitUntil", WAIT_UNTIL, "--postLoadDelay", str(POST_LOAD_DELAY), "--timeLimit", str(int(timeout))]
    return env, extra

def crawl_status(line):
    """The crawler's progress from one of its log lines: (pages done, pages found), or None when the line is not a crawl-statistics line."""
    try:
        d = json.loads(line)
    except ValueError:
        return None
    det = d.get("details") if isinstance(d, dict) and d.get("context") == "crawlStatus" else None
    if not isinstance(det, dict) or "crawled" not in det:
        return None
    try:
        return int(det.get("crawled") or 0), int(det.get("total") or 0)
    except (TypeError, ValueError):
        return None

def crawl(case, profile, url, name=None, behavior_timeout=None, timeout=None, page_load=None, on_progress=None):
    """Capture one page with a saved login. Returns the host path of the .wacz. Raises ValueError (with the reason) when it cannot.
    Limits in seconds: `page_load` for the page to load, `behavior_timeout` for the scrolling, `timeout` for the whole capture.
    `on_progress(done, found)` is called whenever the crawler reports its page counts."""
    from . import capture
    n = safe_name(profile); url = capture.check_url(url, allow_private=False)
    st = docker_state(case)
    if st["problem"]:
        raise ValueError(st["problem"])
    if not (profile_dir(case) / f"{n}.tar.gz").exists():
        raise ValueError(f"no saved login named {n}: sign in to the site first (Collect > Browser capture)")
    s = settings(case); home = Path(s["home"])
    out = name or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + re.sub(r"[^A-Za-z0-9]+", "-", re.sub(r"^https?://", "", url))[:40]
    (home / "crawls").mkdir(parents=True, exist_ok=True)
    (home / "crawls" / "prt-block-rules.yaml").write_text(block_rules_yaml())     # chat and realtime connections of the signed-in account are not loaded
    total = int(timeout or s["timeout"])
    env, extra = crawl_options(page_load or s["page_load"], behavior_timeout or s["behavior_timeout"], total)
    for page in companion_pages(url):
        extra += ["--url", page]
    args = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", *env,
            "-v", f"{home / 'profiles'}:/data/profiles", "-v", f"{home / 'crawls'}:/data", s["image"], "crawl", n, url, out, *extra, "--config", "/data/prt-block-rules.yaml"]
    log(case, f"crawl {n}: {url}")
    def stream(line):
        log(case, "crawl: " + _short(line))
        got = crawl_status(line) if on_progress else None
        if got:
            try:
                on_progress(*got)
            except Exception:
                pass                                                   # progress is a display; it never stops a capture
    code, text = run_cmd(args, total + 300, stream=stream)
    wacz = home / "crawls" / "collections" / out / f"{out}.wacz"
    if code != 0 or not wacz.exists():
        log(case, f"crawl {n}: FAILED (exit {code})")
        raise ValueError("the crawl did not produce a capture: " + (text.strip().splitlines() or ["no output"])[-1][:300])
    log(case, f"crawl {n}: wrote {wacz}")
    rep = scrub_wacz(wacz, url)
    log(case, f"crawl {n}: removed {rep['removed']} line(s) of the signed-in account's own panels from the page text" + (f"; STILL PRESENT: {', '.join(rep['leaks'])}" if rep["leaks"] else ""))
    return wacz

def block_rules_yaml():
    """A crawler config that blocks the signed-in account's chat and realtime connections (datastore/accountchrome.BLOCK_RULES)."""
    from . import accountchrome
    return "blockRules:\n" + "".join(f"  - url: '{r}'\n    type: block\n" for r in accountchrome.BLOCK_RULES)

def scrub_wacz(path, url):
    """Remove the signed-in account's own panels (notifications, friend requests, chats) from the page text a .wacz carries (pages/*.jsonl), and
    keep the package's hashes right (datapackage.json, datapackage-digest.json). The raw records (archive/*.warc.gz) are not changed.
    Returns {removed, leaks}: lines removed, and phrases that still point at the signed-in account (a person should check those)."""
    import hashlib, shutil, tempfile
    from . import accountchrome
    platform = accountchrome.platform_of(url)
    removed, leaks, new = 0, set(), {}
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        for i in infos:
            if i.filename.endswith(".jsonl") and i.filename.startswith("pages/"):
                lines = []
                for line in z.read(i.filename).decode("utf-8", "replace").splitlines():
                    try:
                        d = json.loads(line)
                    except ValueError:
                        lines.append(line); continue
                    if isinstance(d, dict) and d.get("text"):
                        d["text"], n = accountchrome.scrub_text(d["text"], platform)
                        removed += n; leaks.update(accountchrome.leaks(d["text"]))
                        line = json.dumps(d, ensure_ascii=False)
                    lines.append(line)
                new[i.filename] = ("\n".join(lines) + "\n").encode("utf-8")
        if not removed:
            return {"removed": 0, "leaks": sorted(leaks)}
        try:
            dp = json.loads(z.read("datapackage.json"))
        except (KeyError, ValueError):
            dp = None
        if isinstance(dp, dict):
            for r in dp.get("resources", []):
                if r.get("path") in new:
                    r["bytes"] = len(new[r["path"]]); r["hash"] = "sha256:" + hashlib.sha256(new[r["path"]]).hexdigest()
            dp["prtScrubbed"] = f"page text: {removed} line(s) of the signed-in account's own panels removed by public-records-toolkit; archive records unchanged"
            new["datapackage.json"] = json.dumps(dp, indent=2).encode("utf-8")
            if "datapackage-digest.json" in z.namelist():
                dg = json.loads(z.read("datapackage-digest.json"))
                dg["hash"] = "sha256:" + hashlib.sha256(new["datapackage.json"]).hexdigest()
                dg.pop("signedData", None)                                   # a signature over the old package no longer applies
                new["datapackage-digest.json"] = json.dumps(dg, indent=2).encode("utf-8")
        fd, tmp = tempfile.mkstemp(suffix=".wacz", dir=str(Path(path).parent)); os.close(fd)
        with zipfile.ZipFile(tmp, "w") as out:
            for i in infos:
                data = new.get(i.filename)
                out.writestr(i, data if data is not None else z.read(i.filename))
    shutil.move(tmp, path)
    return {"removed": removed, "leaks": sorted(leaks)}

def _short(line):
    """A crawler log line (JSON) as a short readable line."""
    try:
        d = json.loads(line)
        return f"{d.get('logLevel', '')} {d.get('context', '')}: {d.get('message', '')} {json.dumps(d.get('details', {}))[:160] if d.get('logLevel') in ('error', 'warn', 'fatal') else ''}".strip()
    except ValueError:
        return line[:300]

def wacz_text(path, limit=200000):
    """The page text a .wacz holds (from pages/pages.jsonl and extraPages.jsonl)."""
    out = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.endswith("pages.jsonl") or n.endswith("extraPages.jsonl"):
                for line in z.read(n).decode("utf-8", "replace").splitlines():
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("text"):
                        out.append(d["text"])
    return "\n".join(out)[:limit]

def signed_out(text):
    """True when a page's text carries the sign-in form a site shows to visitors who are not signed in: the saved login has expired, and the capture
    holds only what the public sees. Both the offer of a new account and the lost-password link must be there; a signed-in page has neither."""
    low = str(text or "").lower()
    return "create new account" in low and bool(re.search(r"forgot(ten)? (your )?(password|account)", low))

def note_signed_out(case, name):
    """Record on the saved login that it no longer works, as a failed test would."""
    _meta(case, safe_name(name), tested=now(), works=False)
    log(case, f"login {name}: a capture came back signed out; sign in again")

def test_login(case, name, url):
    """Capture `url` quickly with the saved login and say whether what came back is the real page or a login wall. Records the answer on the saved login."""
    from . import capture
    wacz = crawl(case, name, url, behavior_timeout=15, timeout=240, page_load=60)
    text = wacz_text(wacz)
    why = capture.wall_reason(text, "", 200, check_length=False) if text.strip() else "the page came back with no text"
    ok = not why
    _meta(case, safe_name(name), tested=now(), works=ok, url=url)
    log(case, f"login {name}: test {'passed' if ok else 'FAILED: ' + why}")
    return {"works": ok, "reason": why}
