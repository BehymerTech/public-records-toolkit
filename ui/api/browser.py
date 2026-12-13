"""API for Workflows > Browser capture: the browser service (datastore/browsersvc.py) set up and run from the page, no terminal. Changing anything needs an administrator
once accounts exist. The sign-in browser is shown inside the toolkit page; saving the login is the button on that page."""
from datastore import browsersvc, users
from .. import who

def register(routes, ctx):
    def admin_only():
        u = who.user()
        return None if (u is None and not users.count(ctx.case_dir)) or (u and u["role"] == "admin") else (403, {"error": "administrators only"})

    def guard(fn):
        def inner(ctx_, m, body, q=None):
            denied = admin_only()
            if denied:
                return denied
            try:
                return 200, fn(m, body or {})
            except ValueError as e:
                return 400, {"error": str(e)}
            except OSError as e:
                if e.errno == 30:
                    return 400, {"error": "The server may not write to the folder for saved logins (" + str(e.filename) + "): its systemd sandbox only allows the case folder. Allow it once with: sudo systemctl edit public-records-toolkit-ui  and add  [Service]  ReadWritePaths=" + str(e.filename).rsplit("/browser", 1)[0] + "/browser  then: sudo systemctl restart public-records-toolkit-ui. Or choose a folder inside the case folder under Setup."}
                return 400, {"error": str(e)}
        return inner

    def status(ctx_, m, body, q=None):
        return 200, browsersvc.status(ctx.case_dir)

    routes.add("GET", r"/api/browser", status)
    routes.add("PUT", r"/api/browser/settings", guard(lambda m, b: {"settings": browsersvc.set_settings(ctx.case_dir, **{k: b[k] for k in b if k in browsersvc.DEFAULTS})}))
    routes.add("POST", r"/api/browser/build", guard(lambda m, b: browsersvc.build(ctx.case_dir)))
    routes.add("POST", r"/api/browser/login/start", guard(lambda m, b: browsersvc.login_start(ctx.case_dir, b.get("name", ""), b.get("url", ""))))
    routes.add("POST", r"/api/browser/login/save", guard(lambda m, b: browsersvc.login_save(ctx.case_dir)))
    routes.add("POST", r"/api/browser/login/stop", guard(lambda m, b: browsersvc.login_stop(ctx.case_dir, "closed from the page")))
    routes.add("POST", r"/api/browser/test", guard(lambda m, b: browsersvc.test_login(ctx.case_dir, b.get("name", ""), b.get("url", ""))))
    routes.add("DELETE", r"/api/browser/profiles/([a-z0-9_-]+)", guard(lambda m, b: (browsersvc.delete_profile(ctx.case_dir, m.group(1)), {"deleted": m.group(1)})[1]))
