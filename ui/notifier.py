"""Watches the case for things worth a notification and pushes them (datastore/notify.py), and keeps the site's certificate current. One background thread."""
import threading, time
from datastore import notify, users

EVERY = 20                                                # seconds

def active(case):
    """Which accounts may be sent a push: enabled ones; with no login set up, the one unnamed user. A removed or disabled account gets nothing."""
    names = {u["username"] for u in users.listing(case) if not u["disabled"]} if users.count(case) else {""}
    return lambda name: name in names

def once(ctx, log=print):
    notify.scan(ctx.case_dir)
    notify.deliver(ctx.case_dir, active=active(ctx.case_dir))

def start(ctx, log=print):
    def loop():
        said, last = "", time.time()
        while True:
            time.sleep(EVERY)
            try:
                once(ctx, log); said = ""
            except Exception as e:                        # never let the thread die; the same error is logged once
                why = f"notifications: {type(e).__name__}: {e}"
                if why != said:
                    log(why); said = why
            if ctx.https and time.time() - last > 3600:   # renew the toolkit's own certificate, or pick up the files certbot renewed
                last = time.time()
                if ctx.https.apply():
                    log(f"https: {ctx.https.error}")
    t = threading.Thread(target=loop, name="notifier", daemon=True)
    t.start()
    return t
