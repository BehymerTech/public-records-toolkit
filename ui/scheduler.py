"""Runs due connector configs while the web server is up. See runner/schedule.py for what "due" means.

A daemon thread wakes every few minutes (PRT_SCHEDULE_CHECK_MINUTES, default 10), asks runner.schedule which configs are due and runs
them one at a time. Only configs that set a schedule are touched; start the server with --no-scheduler to turn this off.
"""
import os, threading, time

from runner import schedule

def start(case_dir, connectors_dir, log=print):
    minutes = max(1, int(os.environ.get("PRT_SCHEDULE_CHECK_MINUTES", "10") or 10))

    def loop():
        time.sleep(30)                                  # let the server come up before the first check
        while True:
            try:
                schedule.run_due(case_dir, connectors_dir, log=lambda m: log(f"scheduled run: {m}"))
            except Exception as e:                       # never let the thread die
                log(f"scheduler error: {type(e).__name__}: {e}")
            time.sleep(minutes * 60)

    t = threading.Thread(target=loop, name="connector-scheduler", daemon=True)
    t.start()
    return t
