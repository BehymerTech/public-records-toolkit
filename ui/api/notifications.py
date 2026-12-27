"""API for notifications: each signed-in person's own list, read marks, choices and devices (datastore/notify.py)."""
import time
from datastore import notify, webpush
from .. import who

def register(routes, ctx):
    def with_db(fn):
        def run(ctx, m, body, q=None):
            con = notify.connect(ctx.case_dir)
            try:
                return fn(con, who.name(), body if isinstance(body, dict) else {}, q or {})
            except (ValueError, TypeError) as e:
                return 400, {"error": str(e)}
            finally:
                con.close()
        return run

    def lst(con, me, b, q):
        if q.get("count"):
            return 200, {"unread": notify.unread(con, me)}
        rows = notify.listing(con, me, max(1, min(200, int(q.get("limit") or 50))), int(q.get("before") or 0), q.get("unread") == "1")
        return 200, {"rows": rows, "unread": notify.unread(con, me), "kinds": notify.KINDS}

    def read(con, me, b, q):
        if b.get("upto") is not None:
            notify.mark_read(con, me, upto=b["upto"])
        else:
            notify.mark_read(con, me, list(b.get("ids") or [])[:500])
        return 200, {"unread": notify.unread(con, me)}

    def settings(con, me, b, q):
        why = webpush.available()
        return 200, {"prefs": notify.prefs(con, me), "kinds": notify.KINDS, "groups": notify.GROUP, "devices": notify.devices(con, me), "clock": time.strftime("%H:%M"),
                     "push": {"available": not why, "reason": why, "public_key": "" if why else notify.vapid_keys(con)[1]}}

    def save(con, me, b, q):
        return 200, {"prefs": notify.set_prefs(con, me, b)}

    def add(con, me, b, q):
        why = webpush.available()
        if why:
            return 400, {"error": why}
        notify.add_device(con, me, b.get("subscription"), b.get("label"))
        return 200, {"devices": notify.devices(con, me)}

    def remove(con, me, b, q):
        notify.remove_device(con, me, b.get("id"), b.get("endpoint"))
        return 200, {"devices": notify.devices(con, me)}

    def test(con, me, b, q):
        if not notify.devices(con, me):
            return 400, {"error": "no device is set up yet"}
        res = notify.push_to(con, me, {"title": notify.APP, "body": "Test: notifications reach this device.", "link": "#notifications", "unread": notify.unread(con, me)})
        return 200, {"results": [{"label": a, "status": s, "error": e} for a, s, e in res]}

    routes.add("GET", r"/api/notifications", with_db(lst))
    routes.add("POST", r"/api/notifications/read", with_db(read))
    routes.add("GET", r"/api/notifications/settings", with_db(settings))
    routes.add("POST", r"/api/notifications/settings", with_db(save))
    routes.add("POST", r"/api/notifications/devices", with_db(add))
    routes.add("POST", r"/api/notifications/devices/remove", with_db(remove))
    routes.add("POST", r"/api/notifications/test", with_db(test))
