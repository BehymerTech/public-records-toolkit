"""Light local web UI: a tiny stdlib HTTP server, a JSON API assembled from modules in ui/api/, and static pages in ui/static/.
No framework, no build step. Binds to 127.0.0.1 by default.

Add an API: drop a module in ui/api/ with `def register(routes, ctx)`; routes.add(method, pattern, fn). fn(ctx, match, body) -> (status, obj).
Add a page: drop ui/static/pages/<id>.js (exports render(root, api)) and add it to ui/static/pages.json.

usage: python3 -m ui.server --case CASE_DIR [--port 8770] [--host 127.0.0.1]
"""
import argparse, importlib, json, mimetypes, pkgutil, re, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATIC = HERE / "static"
MAX_BODY = 64 * 1024

class Context:
    def __init__(self, case_dir, connectors_dir=None):
        self.case_dir = Path(case_dir)
        self.connectors_dir = Path(connectors_dir or ROOT / "connectors")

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
        importlib.import_module(f"ui.api.{mod.name}").register(routes, ctx)
    return routes

def make_handler(ctx, routes):
    class Handler(BaseHTTPRequestHandler):
        server_version = "prt-ui"
        def log_message(self, *a):
            pass
        def _send(self, code, data, ctype="application/json"):
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy", "default-src 'self'")
            self.end_headers()
            self.wfile.write(body)
        def _host_ok(self):
            # blocks DNS-rebinding: only the address we are actually serving on is accepted
            host = (self.headers.get("Host") or "").lower()
            port = self.server.server_address[1]
            return host in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}") or host == f"{self.server.server_address[0]}:{port}"
        def _handle(self, method):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                fn, mt, allowed = routes.find(method, path)
                if fn is None:
                    return self._send(405 if allowed else 404, {"error": "not found"})
                body = None
                if method in ("POST", "PUT"):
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
                    code, obj = fn(ctx, mt, body)
                except Exception as e:  # keep the server up; report the error text only
                    return self._send(500, {"error": f"{type(e).__name__}: {e}"})
                return self._send(code, obj)
            if method != "GET":
                return self._send(405, {"error": "method not allowed"})
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / rel).resolve()
            if STATIC not in f.parents or not f.is_file():
                return self._send(404, {"error": "not found"})
            self._send(200, f.read_bytes(), (mimetypes.guess_type(f.name)[0] or "application/octet-stream") + ("; charset=utf-8" if f.suffix in (".html", ".js", ".css", ".json") else ""))
        def do_GET(self): self._handle("GET")
        def do_PUT(self): self._handle("PUT")
        def do_POST(self): self._handle("POST")
        def do_DELETE(self): self._handle("DELETE")
    return Handler

def make_server(case_dir, host="127.0.0.1", port=8770, connectors_dir=None):
    ctx = Context(case_dir, connectors_dir)
    return ThreadingHTTPServer((host, port), make_handler(ctx, build_routes(ctx)))

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8770)
    a = ap.parse_args()
    srv = make_server(a.case, a.host, a.port)
    print(f"serving http://{a.host}:{a.port}/  (case: {a.case})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    sys.exit(main())
