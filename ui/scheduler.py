"""Runs due connector configs while the web server is up. See runner/schedule.py for what "due" means.

A daemon thread wakes every few minutes (PRT_SCHEDULE_CHECK_MINUTES, default 10), asks runner.schedule which configs are due and runs
them one at a time. Only configs that set a schedule are touched; start the server with --no-scheduler to turn this off.
"""
import os, threading, time
from pathlib import Path

from runner import schedule

def refresh_tags_if_changed(case_dir, seen, log=print):
    """Re-apply tag rules when config/tags.yaml has changed since the last check (cheap: it is skipped when the file is untouched).
    Tags are also recomputed after every connector run and by the Refresh tags button; this just makes a saved edit take effect on its own."""
    f = Path(case_dir) / "config" / "tags.yaml"
    e = Path(case_dir) / "config" / "employers.yaml"
    mtime = (f.stat().st_mtime if f.exists() else None, e.stat().st_mtime if e.exists() else None)
    if mtime == seen.get("tags"):
        return
    from datastore import employment, store, tags
    from runner.run import RUN_LOCK
    with RUN_LOCK:
        con = store.connect(Path(case_dir) / "datastore" / "case.db")
        try:
            done = employment.refresh_and_tag(con, case_dir)
            con.commit()
        finally:
            con.close()
    seen["tags"] = mtime
    log(f"tags refreshed: {sum(v['entities'] for v in done['tags'].values())} assignments" + (f"; problems: {'; '.join(done['problems'])}" if done["problems"] else ""))

def start(case_dir, connectors_dir, log=print):
    minutes = max(1, int(os.environ.get("PRT_SCHEDULE_CHECK_MINUTES", "10") or 10))

    def loop():
        time.sleep(30)                                  # let the server come up before the first check
        seen = {}
        while True:
            try:
                refresh_tags_if_changed(case_dir, seen, log)
            except Exception as e:
                log(f"tag refresh error: {type(e).__name__}: {e}")
            try:
                from runner import pipeline
                pipeline.run_all(case_dir, connectors_dir, log=lambda m: log(m))          # anything dropped in the dropbox since the last check
            except Exception as e:
                log(f"pipeline error: {type(e).__name__}: {e}")
            try:
                schedule.run_due(case_dir, connectors_dir, log=lambda m: log(f"scheduled run: {m}"))
            except Exception as e:                       # never let the thread die
                log(f"scheduler error: {type(e).__name__}: {e}")
            time.sleep(minutes * 60)

    t = threading.Thread(target=loop, name="connector-scheduler", daemon=True)
    t.start()
    return t
