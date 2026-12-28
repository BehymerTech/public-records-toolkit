"""Light local web UI: a tiny stdlib HTTP server, a JSON API assembled from modules in ui/api/, and static pages in ui/static/.
No framework, no build step. Binds to 127.0.0.1 by default.

Add an API: drop a module in ui/api/ with `def register(routes, ctx)`; routes.add(method, pattern, fn). fn(ctx, match, body) -> (status, obj).
Add a page: drop ui/static/pages/<id>.js (exports render(root, api)) and add it to ui/static/pages.json, and as a tab of a section in ui/static/sections.json (the menu).

usage: python3 -m ui.server --case CASE_DIR [--port 8770] [--host ::] [--allow-host NAME ...]
Defaults can come from the environment (used by the systemd unit): PRT_CASE, PRT_HOST, PRT_PORT, PRT_ALLOWED_HOSTS (comma-separated).

By default it listens on every address of the machine (IPv6 "::" is dual-stack and also takes IPv4; falls back to 0.0.0.0).
The Host header must be an IP address, localhost, this machine's hostname, or a name given with --allow-host. That blocks
DNS-rebinding pages while letting you browse to http://<any-of-this-host's-IPs>:8770/. There is no login.
"""
import argparse, importlib, ipaddress, json, mimetypes, os, pkgutil, re, signal, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .responses import Raw, RawFile, byte_range

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATIC = HERE / "static"
MAX_BODY = 64 * 1024
MAX_UPLOAD = 12 * 1024 * 1024                  # images attached to entities
RAW_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf", "application/octet-stream", "image/tiff", "text/plain", "text/markdown", "application/zip", "application/x-zip-compressed")
MAX_DROPBOX = 300 * 1024 * 1024                # one file dropped into the dropbox (PDF, scan, text)

# Where phones and browsers look for an icon when they do not read the page's own links
ICON_PATHS = re.compile(r"/(apple-touch-icon(-\d+x\d+)?(-precomposed)?\.png|favicon\.ico)")

def reexec():
    """Replace this process with a fresh copy of itself (same PID, same arguments). Open sockets are not inherited, so the port is
    released and re-bound by the new process. systemd sees nothing happen, so this needs no root and no unit change."""
    os.execv(sys.executable, [sys.executable] + sys.orig_argv[1:])

CSP = "default-src 'self'; frame-src http: https:; connect-src 'self' http: https:"
OPEN_PATHS = {"/api/auth/me", "/api/auth/login", "/api/auth/setup", "/api/auth/logout", "/api/site/ca.crt"}
# POSTs that change nothing in the case (a long text to read aloud; a person's own notification marks, choices and devices): viewers may use them
READ_ONLY_POSTS = {"/api/tts/prepare", "/api/notifications/read", "/api/notifications/settings", "/api/notifications/devices", "/api/notifications/devices/remove", "/api/notifications/test"}

class Context:
    def __init__(self, case_dir, connectors_dir=None, allowed_hosts=()):
        self.started = time.time()
        self.scheduler = False                  # main() turns this on when the background scheduler runs
        self.restart = reexec                   # replaceable so tests never exec
        self.case_dir = Path(case_dir)
        self.connectors_dir = Path(connectors_dir or ROOT / "connectors")
        names = {"localhost", socket.gethostname().lower(), socket.getfqdn().lower()}
        self.base_hosts = names | {h.lower() for h in allowed_hosts if h}
        from .https import names_for
        self.allowed_hosts = self.base_hosts | names_for(self.case_dir)
        self.redirect_names = set()             # names whose plain-HTTP page visits are sent to HTTPS (Settings > Site address)
        self.https = None                       # the HTTPS listener (ui/https.py), set by make_server

def host_name(header):
    """Hostname part of a Host header ('[::1]:8770' -> '::1', 'a.b:80' -> 'a.b')."""
    h = (header or "").strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else ""
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h

def host_allowed(header, allowed):
    name = host_name(header)
    if not name:
        return False
    if name in allowed:
        return True
    try:
        ipaddress.ip_address(name.split("%")[0])   # an IP literal cannot be a rebinding hostname
        return True
    except ValueError:
        return False

class Routes:
    def __init__(self):
        self.table = []
    def add(self, method, pattern, fn):
        self.table.append((method, re.compile(pattern + r"$"), fn))
    def find(self, method, path):
        allowed = False
        for m, rx, fn in self.table:
            mt = rx.match(path)
            if mt:
                if m == method:
                    return fn, mt, True
                allowed = True
        return None, None, allowed

def build_routes(ctx):
    routes = Routes()
    from . import api
    for mod in pkgutil.iter_modules(api.__path__):
        if mod.name.startswith("_"):
            continue
        importlib.import_module(f"ui.api.{mod.name}").register(routes, ctx)
    return routes

def make_handler(ctx, routes):
    class Handler(BaseHTTPRequestHandler):
        server_version = "prt-ui"
        def log_message(self, *a):
            pass
        def _send(self, code, data, ctype="application/json", headers=None):
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(code)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if ctype.startswith("text/html") and "Content-Security-Policy" not in (headers or {}):
                # our own scripts and styles only; embedded views (iframes) may be any http(s) page listed in config/views.yaml
                self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        def _send_file(self, obj):
            # a file from disk, in pieces; a single Range is honoured so audio and video can seek
            try:
                size = obj.path.stat().st_size
                f = obj.path.open("rb")
            except OSError:
                return self._send(404, {"error": "file not available"})
            with f:
                rng = byte_range(self.headers.get("Range"), size)
                if rng == "bad":
                    return self._send(416, {"error": "range not satisfiable"}, headers={"Content-Range": f"bytes */{size}"})
                start, end = rng or (0, size - 1)
                self.send_response(206 if rng else 200)
                for k, v in obj.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Type", obj.ctype)
                self.send_header("Content-Length", str(max(0, end - start + 1)))
                self.send_header("Accept-Ranges", "bytes")
                if rng:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command == "HEAD":
                    return
                f.seek(start)
                left = end - start + 1
                try:
                    while left > 0:
                        chunk = f.read(min(1 << 20, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk); left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):       # the player moved on (a seek, or the page closed)
                    self.close_connection = True
        def _host_ok(self):
            # blocks DNS-rebinding: the Host header must be an IP literal or a name we were told about
            return host_allowed(self.headers.get("Host"), ctx.allowed_hosts)
        def _handle(self, method):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            parsed = urlparse(self.path)
            path = parsed.path
            query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
            if path.startswith("/api/"):
                from datastore import users as _users
                from . import who
                from .api.auth import _cookie
                who.set_secure(getattr(self.server, "secure", False))
                tok = _cookie(self.headers.get("Cookie"), who.secure())
                who.set_token(tok); who.set(_users.from_token(ctx.case_dir, tok))
                if path not in OPEN_PATHS and _users.count(ctx.case_dir) > 0:
                    u = who.user()
                    if u is None:
                        return self._send(401, {"error": "sign in", "login_required": True})
                    if u["role"] == "viewer" and method != "GET" and not (method == "POST" and path in READ_ONLY_POSTS):
                        return self._send(403, {"error": "your account can read but not change the case"})
                fn, mt, allowed = routes.find(method, path)
                if fn is None:
                    return self._send(405 if allowed else 404, {"error": "not found"})
                body = None
                if method == "DELETE":                       # no body, but a write: same cross-origin refusal
                    origin = self.headers.get("Origin")
                    if origin and urlparse(origin).netloc != self.headers.get("Host"):
                        return self._send(403, {"error": "cross-origin write refused"})
                ctype_in = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                raw_ok = ctype_in in RAW_TYPES or (path == "/api/dropbox" and ctype_in != "application/json")   # the dropbox takes any kind the browser names (message/rfc822, Word, ...): its own check goes by file name
                if method == "POST" and raw_ok:                               # an upload: the bytes are the body
                    origin = self.headers.get("Origin")
                    if origin and urlparse(origin).netloc != self.headers.get("Host"):
                        return self._send(403, {"error": "cross-origin write refused"})
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > (MAX_DROPBOX if path == "/api/dropbox" else MAX_UPLOAD):
                        self.close_connection = True
                        return self._send(413, {"error": f"upload larger than {(MAX_DROPBOX if path == '/api/dropbox' else MAX_UPLOAD) // 1048576} MB"})
                    body = {"raw": self.rfile.read(n), "content_type": ctype_in, "filename": unquote(self.headers.get("X-Filename") or "")[:200]}
                elif method in ("POST", "PUT"):
                    if "application/json" not in (self.headers.get("Content-Type") or ""):
                        return self._send(415, {"error": "content-type must be application/json"})
                    origin = self.headers.get("Origin")
                    if origin and urlparse(origin).netloc != self.headers.get("Host"):
                        return self._send(403, {"error": "cross-origin write refused"})
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > MAX_BODY:
                        return self._send(413, {"error": "body too large"})
                    try:
                        body = json.loads(self.rfile.read(n) or b"{}")
                    except json.JSONDecodeError:
                        return self._send(400, {"error": "invalid JSON"})
                try:
                    code, obj = fn(ctx, mt, body, query)
                except Exception as e:  # keep the server up; report the error text only
                    return self._send(500, {"error": f"{type(e).__name__}: {e}"})
                if isinstance(obj, RawFile):
                    return self._send_file(obj) if code == 200 else self._send(code, {"error": "file not available"})
                if isinstance(obj, Raw):
                    return self._send(code, obj.data, obj.ctype, obj.headers)
                return self._send(code, obj)
            if method != "GET":
                return self._send(405, {"error": "method not allowed"})
            if path in ("/", "") and not getattr(self.server, "secure", False) and ctx.https and ctx.https.srv and host_name(self.headers.get("Host")) in ctx.redirect_names:
                port = "" if ctx.https.port == 443 else f":{ctx.https.port}"
                return self._send(302, b"", "text/plain", {"Location": f"https://{host_name(self.headers.get('Host'))}{port}/"})
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            if ICON_PATHS.fullmatch(path):
                rel = "icons/favicon-32.png" if path == "/favicon.ico" else "icons/apple-touch-icon.png"
            if ctx.https and (rel.startswith("icons/") or rel.endswith(".webmanifest")):
                ctx.https.note(self.client_address[0], f"{self.command} {path} {'https' if getattr(self.server, 'secure', False) else 'http'} [{(self.headers.get('User-Agent') or '')[:140]}]")
            f = (STATIC / rel).resolve()
            if STATIC not in f.parents or not f.is_file():
                return self._send(404, {"error": "not found"})
            if rel == "index.html" and getattr(self.server, "secure", False) and ctx.https and ctx.https.own:
                # iPhones do not fetch a home-screen icon from a site whose certificate they were told to trust by hand, so the icon (nothing else) is also offered at the plain address
                host = host_name(self.headers.get("Host")); plain = f"http://{'[' + host + ']' if ':' in host else host}:{ctx.http_port}"
                page = f.read_bytes().replace(b'<link rel="apple-touch-icon"', f'<link rel="apple-touch-icon" sizes="180x180" href="{plain}/apple-touch-icon.png">\n<link rel="apple-touch-icon"'.encode(), 1)
                return self._send(200, page, "text/html; charset=utf-8", {"Content-Security-Policy": f"{CSP}; img-src 'self' {plain}/apple-touch-icon.png"})
            self._send(200, f.read_bytes(), ("application/manifest+json" if f.suffix == ".webmanifest" else mimetypes.guess_type(f.name)[0] or "application/octet-stream") + ("; charset=utf-8" if f.suffix in (".html", ".js", ".css", ".json") else ""))
        def do_GET(self): self._handle("GET")
        def do_HEAD(self):                               # pages and icons only; the API is asked with GET
            self._send(405, {"error": "method not allowed"}) if urlparse(self.path).path.startswith("/api/") else self._handle("GET")
        def do_PUT(self): self._handle("PUT")
        def do_POST(self): self._handle("POST")
        def do_DELETE(self): self._handle("DELETE")
    return Handler

class DualStackServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True
    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

class V4Server(ThreadingHTTPServer):
    daemon_threads = True

def make_server(case_dir, host="::", port=8770, connectors_dir=None, allowed_hosts=()):
    ctx = Context(case_dir, connectors_dir, allowed_hosts)
    handler = make_handler(ctx, build_routes(ctx))
    if host in ("::", ""):
        try:
            srv = DualStackServer(("::", port), handler)
        except OSError:          # no IPv6 on this machine
            srv = V4Server(("0.0.0.0", port), handler)
    else:
        srv = (DualStackServer if ":" in host else V4Server)((host, port), handler)
    srv.ctx = ctx
    from .https import Https
    ctx.https = Https(ctx, handler, host)
    ctx.http_port = srv.server_address[1]
    return srv

def pidfile(case, port):
    """Where a running server writes its process id: <case>/runs/ui-server-<port>.pid (tools/server_restart.py reads it)."""
    return Path(case) / "runs" / f"ui-server-{port}.pid"

def _on_hup(ctx, log):
    """SIGHUP: restart in place, with the same checks as the Settings button (no run in progress, the code on disk loads). Refused restarts are logged."""
    def handler(signum, frame):
        def go():
            from .api.settings import restart_enabled, safe_to_restart
            code, why = (403, "restart is turned off (PRT_ALLOW_RESTART=0)") if not restart_enabled() else safe_to_restart()
            if code:
                log(f"restart refused: {why}"); return
            log("restarting (SIGHUP)"); ctx.restart()
        threading.Thread(target=go, daemon=True).start()
    return handler

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    env = os.environ.get
    ap.add_argument("--case", default=env("PRT_CASE"), required=not env("PRT_CASE"))
    ap.add_argument("--host", default=env("PRT_HOST", "::"))
    ap.add_argument("--port", type=int, default=int(env("PRT_PORT", "8770")))
    ap.add_argument("--allow-host", action="append", default=[x for x in env("PRT_ALLOWED_HOSTS", "").split(",") if x],
                    help="extra hostname accepted in the Host header (repeatable)")
    ap.add_argument("--no-scheduler", action="store_true", default=env("PRT_SCHEDULER", "1") == "0",
                    help="do not run scheduled connector configs while the server is up")
    a = ap.parse_args()
    srv = make_server(a.case, a.host, a.port, allowed_hosts=a.allow_host)
    print(f"serving on {a.host or 'all addresses'} port {a.port} (case: {a.case}); try http://{socket.gethostname()}:{a.port}/", flush=True)
    pf = pidfile(a.case, a.port)
    try:
        pf.parent.mkdir(parents=True, exist_ok=True); pf.write_text(f"{os.getpid()}\n")
    except OSError:
        pass
    signal.signal(signal.SIGHUP, _on_hup(srv.ctx, lambda m: print(m, flush=True)))
    why = srv.ctx.https.apply()
    if why or srv.ctx.https.srv:
        print(why or f"https on port {srv.ctx.https.port}: {', '.join(sorted(srv.ctx.allowed_hosts - srv.ctx.base_hosts))}", flush=True)
    from . import notifier
    notifier.start(srv.ctx, log=lambda m: print(m, flush=True))
    srv.ctx.scheduler = not a.no_scheduler
    if not a.no_scheduler:
        from . import scheduler
        scheduler.start(a.case, ROOT / "connectors", log=lambda m: print(m, flush=True))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    sys.exit(main())
