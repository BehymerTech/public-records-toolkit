"""API tokens: list which are set (never their values), set one, clear one. See runner/secrets.py."""
from runner import config, secrets

def register(routes, ctx):
    def specs():
        return config.discover(ctx.connectors_dir)

    def listing(ctx, m, body, q=None):
        return 200, secrets.status(ctx.case_dir, specs())

    def put(ctx, m, body, q=None):
        try:
            secrets.put(ctx.case_dir, specs(), m.group(1), (body or {}).get("value", ""))
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"ok": True}

    def clear(ctx, m, body, q=None):
        try:
            secrets.clear(ctx.case_dir, specs(), m.group(1))
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"ok": True}

    routes.add("GET", r"/api/secrets", listing)
    routes.add("PUT", r"/api/secrets/([A-Z][A-Z0-9_]{2,63})", put)
    routes.add("DELETE", r"/api/secrets/([A-Z][A-Z0-9_]{2,63})", clear)
