"""API for the Connectors page: list connectors, view and save connector instance configs."""
import re
from runner import config

def register(routes, ctx):
    def specs():
        return config.discover(ctx.connectors_dir)

    def list_connectors(ctx, m, body, q=None):
        return 200, [config.public_spec(s) for s in specs().values()]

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
            return 200, config.save(ctx.case_dir, specs(), m.group(1), (body or {}).get("connector", ""), (body or {}).get("inputs", {}))
        except config.ConfigError as e:
            return 400, {"error": str(e)}

    routes.add("GET", r"/api/connectors", list_connectors)
    routes.add("GET", r"/api/configs", list_configs)
    routes.add("GET", r"/api/configs/([^/]+)", get_config)
    routes.add("PUT", r"/api/configs/([^/]+)", put_config)
