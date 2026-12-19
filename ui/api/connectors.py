"""API for the Connectors page: list connectors, view and save connector instance configs."""
import re
from runner import config, schedule

def register(routes, ctx):
    def specs():
        return config.discover(ctx.connectors_dir)

    def list_connectors(ctx, m, body, q=None):
        from runner import run as runner_mod
        return 200, [config.public_spec(s) | {"once_blocked": runner_mod.once_blocked(ctx.case_dir, s)} for s in specs().values()]

    def list_configs(ctx, m, body, q=None):
        return 200, config.list_configs(ctx.case_dir)

    def get_config(ctx, m, body, q=None):
        try:
            return 200, config.load(ctx.case_dir, m.group(1))
        except FileNotFoundError:
            return 404, {"error": "no such config"}
        except config.ConfigError as e:
            return 400, {"error": str(e)}

    def put_config(ctx, m, body, q=None):
        try:
            cred = (body or {}).get("credentials") or {}
            if not isinstance(cred, dict):
                return 400, {"error": "credentials must be name: value pairs"}
            return 200, config.save(ctx.case_dir, specs(), m.group(1), (body or {}).get("connector", ""), (body or {}).get("inputs", {}), (body or {}).get("schedule", "manual"), (body or {}).get("at", ""), cred)
        except config.ConfigError as e:
            return 400, {"error": str(e)}

    def clear_credential(ctx, m, body, q=None):
        """Forget one stored credential of a config (its value is never sent back, only whether it is set)."""
        from runner import secrets
        try:
            cfg = config.load(ctx.case_dir, m.group(1))
        except (FileNotFoundError, config.ConfigError):
            return 404, {"error": "no such config"}
        spec = specs().get(cfg["connector"]) or {}
        if m.group(2) not in {c["name"] for c in spec.get("credentials") or []}:
            return 400, {"error": "that connector has no such credential"}
        secrets.config_clear(ctx.case_dir, cfg["name"], m.group(2))
        return 200, {"credentials_set": secrets.config_set(ctx.case_dir, cfg["name"])}

    def schedule_status(ctx, m, body, q=None):
        return 200, schedule.statuses(ctx.case_dir, ctx.connectors_dir)

    routes.add("GET", r"/api/schedule", schedule_status)
    routes.add("GET", r"/api/connectors", list_connectors)
    routes.add("GET", r"/api/configs", list_configs)
    routes.add("GET", r"/api/configs/([^/]+)", get_config)
    routes.add("PUT", r"/api/configs/([^/]+)", put_config)
    routes.add("DELETE", r"/api/configs/([^/]+)/credentials/([A-Z][A-Z0-9_]{2,63})", clear_credential)
