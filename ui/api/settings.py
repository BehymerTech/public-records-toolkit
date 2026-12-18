"""API for the Settings page: what is running, and a restart that needs no terminal and no root password.

Restart replaces the server process with a fresh copy of itself (os.execv: same PID, same arguments), so it works the same under
systemd, in a terminal or in a container, and picks up code changes after an update. Before it does, it checks that the new code
imports cleanly, so a broken update cannot take the page down, and it refuses while a connector run is writing evidence.
Turn the button off with PRT_ALLOW_RESTART=0."""
import os, subprocess, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def _git(*args):
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""

def repo_url():
    """The repository's web address, read from this checkout's git remote (never written into the code, so a fork shows its own)."""
    u = _git("remote", "get-url", "origin")
    if u.startswith("git@"):
        u = "https://" + u[4:].replace(":", "/", 1)
    elif u.startswith("ssh://git@"):
        u = "https://" + u[len("ssh://git@"):]
    u = u[:-4] if u.endswith(".git") else u
    return u if u.startswith("https://") and "@" not in u else ""

def restart_enabled():
    return os.environ.get("PRT_ALLOW_RESTART", "1") != "0"

def safe_to_restart(force=False):
    """(None, None) when the server may restart now, else (HTTP status, reason). Used by the Settings button and by a SIGHUP (tools/server_restart.py)."""
    from runner import run as runner
    if runner.RUN_LOCK.locked() and not force:
        return 409, "a connector run is in progress; restarting now would cut it off. Wait for it to finish."
    check = subprocess.run([sys.executable, "-c", "import ui.server, runner.run"], cwd=ROOT, capture_output=True, text=True, timeout=30)
    if check.returncode != 0:
        return 500, "the code on disk does not load, so the server was NOT restarted. " + (check.stderr.strip().splitlines() or [""])[-1][:300]
    return None, None

def register(routes, ctx):
    def info(ctx, m, body, q=None):
        return 200, {
            "commit": _git("rev-parse", "--short", "HEAD"), "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "repo_url": repo_url(), "last_commit": _git("log", "-1", "--format=%cs %s")[:120], "python": sys.version.split()[0],
            "case_dir": str(ctx.case_dir), "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ctx.started)),
            "uptime_seconds": int(time.time() - ctx.started), "scheduler": ctx.scheduler,
            "scheduler_minutes": int(os.environ.get("PRT_SCHEDULE_CHECK_MINUTES", "10") or 10),
            "managed_by": "systemd" if os.environ.get("INVOCATION_ID") else "a terminal or other launcher",
            "restart_enabled": restart_enabled(), "hosts": sorted(ctx.allowed_hosts),
        }

    def restart(ctx, m, body, q=None):
        if not restart_enabled():
            return 403, {"error": "restart is turned off on this server (PRT_ALLOW_RESTART=0)"}
        code, why = safe_to_restart((body or {}).get("force"))
        if code:
            return code, {"error": why}
        threading.Timer(1.0, ctx.restart).start()           # after this reply has been sent
        return 202, {"restarting": True}

    routes.add("GET", r"/api/settings", info)
    routes.add("POST", r"/api/settings/restart", restart)
