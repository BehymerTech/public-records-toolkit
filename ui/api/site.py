"""API for the site's address: the names it answers to, HTTPS, and the certificate a phone must trust (datastore/sitecert.py, ui/https.py). Administrators change it."""
import json, socket
from datastore import sitecert, users
from .. import who
from ..responses import Raw

def register(routes, ctx):
    def state(ctx):
        s = sitecert.settings(ctx.case_dir); h = ctx.https
        on = bool(h and h.srv)
        port = "" if h and h.port == 443 else f":{h.port if h else ''}"
        names = s["names"] or []
        return {"settings": s, "running": on, "http_port": getattr(ctx, "http_port", 0), "error": h.error if h else "", "missing": sitecert.available(), "suggested": socket.gethostname().split(".")[0].lower() + ".local",
                "names": [{"name": n, "lookup": sitecert.lookup(n), "advice": sitecert.advice(n), "url": f"https://{n}{port}/" if on else ""} for n in names],
                "certificate": sitecert.describe(ctx.case_dir, s) if s["https"] else None}

    def get(ctx, m, body, q=None):
        return 200, state(ctx)

    def put(ctx, m, body, q=None):
        u = who.user()
        if users.count(ctx.case_dir) and not (u and u["role"] == "admin"):
            return 403, {"error": "administrators only"}
        if ctx.https is None:
            return 400, {"error": "this server was started without the HTTPS side"}
        old = sitecert.settings(ctx.case_dir)
        try:
            sitecert.save(ctx.case_dir, body)
        except ValueError as e:
            return 400, {"error": str(e)}
        why = ctx.https.apply()
        if why:                                               # keep what worked: a port in use or an unwritable folder must not replace a good setting
            sitecert.settings_path(ctx.case_dir).write_text(json.dumps(old, indent=1)); ctx.https.apply()
            return 400, {"error": why + ". Nothing was changed"}
        return 200, state(ctx)

    def ca(ctx, m, body, q=None):
        """The authority's public certificate, for a phone to install. Public by nature (it holds no key), so it needs no sign-in."""
        s = sitecert.settings(ctx.case_dir); f = sitecert.home(ctx.case_dir) / "ca.crt"
        if not s["https"] or s["mode"] != "own" or not f.exists():
            return 404, {"error": "this site does not use its own certificate authority"}
        return 200, Raw(f.read_bytes(), "application/x-x509-ca-cert", {"Content-Disposition": 'attachment; filename="public-records-toolkit-ca.crt"'})

    routes.add("GET", r"/api/site", get)
    routes.add("PUT", r"/api/site", put)
    routes.add("GET", r"/api/site/ca\.crt", ca)
