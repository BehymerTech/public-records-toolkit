"""API for the Run button: start a saved connector config in the background, poll its status, list recent runs."""
from runner import config
from ui.jobs import Busy, JobManager

def register(routes, ctx):
    jobs = JobManager(ctx.case_dir, ctx.connectors_dir)

    def start(ctx, m, body, q=None):
        body = body or {}
        try:
            return 202, jobs.start(body.get("config", ""), bool(body.get("accept_restricted")))
        except FileNotFoundError:
            return 404, {"error": "no such config"}
        except config.ConfigError as e:
            return 400, {"error": str(e)}
        except Busy as e:
            return 409, {"error": str(e)}

    def get(ctx, m, body, q=None):
        j = jobs.get(m.group(1))
        return (200, j) if j else (404, {"error": "no such run"})

    def listing(ctx, m, body, q=None):
        return 200, jobs.recent((q or {}).get("config"))

    routes.add("POST", r"/api/runs", start)
    routes.add("GET", r"/api/runs", listing)
    routes.add("GET", r"/api/runs/([0-9a-f]{12})", get)
