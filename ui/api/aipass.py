"""API for Collect > AI pass (datastore/aiprompt.py): the prompt, the case's own instructions, and a test of the model. Administrators change it and run the test."""
import threading
from datastore import aiprompt, enrich, users
from .. import who

TESTS, LOCK = {}, threading.Lock()                            # case folder -> the running or last test (kept until the server restarts)

def register(routes, ctx):
    def admin(ctx):
        u = who.user()
        return not users.count(ctx.case_dir) or bool(u and u["role"] == "admin")

    def state(ctx):
        cfg = enrich.settings(ctx.case_dir); cmd, source = aiprompt.command(ctx.case_dir)
        return {**aiprompt.current(ctx.case_dir), "fixed": aiprompt.FIXED.split("\nCASE DATA.")[0].replace("{{", "{").replace("}}", "}").replace("{fields}", ", ".join(cfg["fields"])),
                "command": aiprompt.shown_command(cmd) if admin(ctx) else "", "command_source": source, "auto_apply": cfg["auto_apply"], "max": aiprompt.MAX, "test": TESTS.get(str(ctx.case_dir))}

    def get(ctx, m, body, q=None):
        return 200, state(ctx)

    def put(ctx, m, body, q=None):
        if not admin(ctx):
            return 403, {"error": "administrators only"}
        b = body if isinstance(body, dict) else {}
        if b.get("text") is not None and not isinstance(b["text"], str):
            return 400, {"error": "text must be text"}
        try:
            aiprompt.save(ctx.case_dir, b.get("text"), b.get("version"), who.name())
        except aiprompt.Conflict as e:
            return 409, {"error": str(e), "current": state(ctx)}
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, state(ctx)

    def full(ctx, m, body, q=None):
        """The whole prompt as it is sent, around an invented task: what another model would be given."""
        return 200, {"prompt": aiprompt.build(ctx.case_dir, [dict(aiprompt.TEST_TASK)], enrich.settings(ctx.case_dir)["fields"])}

    def test(ctx, m, body, q=None):
        if not admin(ctx):
            return 403, {"error": "administrators only"}
        text = body.get("text") if isinstance(body, dict) else None
        if text is not None and not (isinstance(text, str) and aiprompt.MIN <= len(text.strip()) <= aiprompt.MAX):
            return 400, {"error": f"the instructions must be {aiprompt.MIN} to {aiprompt.MAX:,} characters long"}
        key, case = str(ctx.case_dir), ctx.case_dir
        with LOCK:
            if (TESTS.get(key) or {}).get("running"):
                return 409, {"error": "a test is already running"}
            TESTS[key] = {"running": True}
        def go():
            try:
                r = aiprompt.test(case, text)
            except Exception as e:                            # a test must end with an answer, whatever went wrong
                r = {"ok": False, "seconds": 0, "steps": [{"name": "The test ran", "ok": False, "needed": True, "detail": f"{type(e).__name__}: {e}"}], "reply": ""}
            TESTS[key] = {**r, "running": False}
        threading.Thread(target=go, daemon=True).start()
        return 202, TESTS[key]

    routes.add("GET", r"/api/aipass", get)
    routes.add("PUT", r"/api/aipass", put)
    routes.add("GET", r"/api/aipass/full", full)
    routes.add("GET", r"/api/aipass/test", lambda ctx, m, body, q=None: (200, TESTS.get(str(ctx.case_dir)) or {}))
    routes.add("POST", r"/api/aipass/test", test)
