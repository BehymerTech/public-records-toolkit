"""API for login: who am I, sign in and out, first-account setup, and user management (admins)."""
from datastore import users
from .. import who

COOKIE = "prt_session"
SECURE_COOKIE = "__Host-prt_session"        # over HTTPS: its own name, because a browser never lets the plain site replace a cookie marked Secure

def _cookie(h, secure=False):
    for part in (h or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == (SECURE_COOKIE if secure else COOKIE):
            return v
    return ""

def _set_cookie(tok, age):
    name, extra = (SECURE_COOKIE, "; Secure") if who.secure() else (COOKIE, "")
    return {"Set-Cookie": f"{name}={tok}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{extra}"}

def register(routes, ctx):
    def me(ctx, m, body, q=None):
        n = users.count(ctx.case_dir)
        u = who.user()
        return 200, {"login_required": n > 0, "setup_needed": n == 0, "user": u}

    def setup(ctx, m, body, q=None):
        if users.count(ctx.case_dir):
            return 403, {"error": "login is already set up; sign in"}
        b = body or {}
        try:
            u = users.create(ctx.case_dir, b.get("username"), b.get("password"), b.get("display", ""), "admin")
        except ValueError as e:
            return 400, {"error": str(e)}
        # the comments and history written before there were users belong to the first account
        from datastore import store
        from . import _db
        con = store.connect(_db.path(ctx))
        try:
            con.execute("UPDATE comments SET author=? WHERE kind='human'", (u,))
            con.commit()
        finally:
            con.close()
        tok = users.login(ctx.case_dir, u, b.get("password"))
        from ..responses import Raw
        return 200, Raw(b'{"ok": true}', "application/json", _set_cookie(tok, users.SESSION_DAYS * 86400))

    def login(ctx, m, body, q=None):
        b = body or {}
        try:
            tok = users.login(ctx.case_dir, b.get("username"), b.get("password"))
        except PermissionError as e:
            return 429, {"error": str(e)}
        if not tok:
            return 401, {"error": "wrong username or password"}
        from ..responses import Raw
        return 200, Raw(b'{"ok": true}', "application/json", _set_cookie(tok, users.SESSION_DAYS * 86400))

    def logout(ctx, m, body, q=None):
        from ..responses import Raw
        users.logout(ctx.case_dir, who.token())
        return 200, Raw(b'{"ok": true}', "application/json", _set_cookie("", 0))

    def admin_only():
        u = who.user()
        return None if (u is None and not users.count(ctx.case_dir)) or (u and u["role"] == "admin") else (403, {"error": "administrators only"})

    def lst(ctx, m, body, q=None):
        return admin_only() or (200, users.listing(ctx.case_dir))

    def add(ctx, m, body, q=None):
        deny = admin_only()
        if deny: return deny
        b = body or {}
        try:
            return 200, {"username": users.create(ctx.case_dir, b.get("username"), b.get("password"), b.get("display", ""), b.get("role", "investigator"), b.get("email", ""))}
        except ValueError as e:
            return 400, {"error": str(e)}

    def edit(ctx, m, body, q=None):
        deny = admin_only()
        if deny: return deny
        b = body or {}
        try:
            users.update(ctx.case_dir, m.group(1), b.get("role"), b.get("display"), b.get("disabled"), b.get("password"))
        except KeyError:
            return 404, {"error": "no such user"}
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"username": m.group(1)}

    def my_password(ctx, m, body, q=None):
        u = who.user()
        b = body or {}
        if not u:
            return 401, {"error": "sign in first"}
        if not users.login(ctx.case_dir, u["username"], b.get("current")):
            return 400, {"error": "the current password is not right"}
        try:
            users.update(ctx.case_dir, u["username"], password=b.get("new") or "")
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"ok": True}

    routes.add("GET", r"/api/auth/me", me)
    routes.add("POST", r"/api/auth/setup", setup)
    routes.add("POST", r"/api/auth/login", login)
    routes.add("POST", r"/api/auth/logout", logout)
    routes.add("POST", r"/api/auth/password", my_password)
    routes.add("GET", r"/api/users", lst)
    routes.add("POST", r"/api/users", add)
    routes.add("PUT", r"/api/users/([a-z][a-z0-9._-]{1,31})", edit)
