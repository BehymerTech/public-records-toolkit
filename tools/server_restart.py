#!/usr/bin/env python3
"""Restart the running web server for a case, in place (same process, same port), the way Settings > Restart the server does.
For whoever runs the server, not an end-user step: end users use the Settings button.

usage: server_restart.py <case> [--port 8770]

Reads <case>/runs/ui-server-<port>.pid, checks that process is this toolkit's server, and sends it SIGHUP. The server restarts only when no
connector run is in progress and the code on disk loads (otherwise it keeps running and logs why). Waits until the new process answers."""
import os, signal, sys, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ui.server import pidfile   # noqa: E402

def main(argv):
    if len(argv) < 2 or argv[1].startswith("-"):
        raise SystemExit(__doc__)
    case = Path(argv[1])
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else int(os.environ.get("PRT_PORT", "8770"))
    pf = pidfile(case, port)
    if not pf.exists():
        raise SystemExit(f"no server pidfile at {pf}: is the server running for this case on port {port}?")
    pid = int(pf.read_text().strip())
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        raise SystemExit(f"process {pid} (from {pf}) is not running: start the server again")
    if "ui.server" not in cmd:
        raise SystemExit(f"process {pid} is not the toolkit's server ({cmd[:120]}); not signalling it")
    url = f"http://localhost:{port}/api/auth/me"
    def started():
        try:
            return urllib.request.urlopen(url, timeout=3).status
        except Exception as e:
            return getattr(e, "code", None)
    before = pf.stat().st_mtime_ns                                       # the server rewrites its pidfile when it starts
    os.kill(pid, signal.SIGHUP)
    for _ in range(80):
        time.sleep(0.5)
        if pf.stat().st_mtime_ns != before and started():
            print(f"restarted: server {pid} is answering on port {port}")
            return 0
    raise SystemExit(f"the server on port {port} did not restart within 40 s; it refuses while a connector run is in progress or when the code "
                     "on disk does not load: its log says which")

if __name__ == "__main__":
    sys.exit(main(sys.argv))
