#!/usr/bin/env python3
"""Render the systemd unit and its environment file from the templates in packaging/systemd/. Standard library only.

usage: render_systemd_unit.py --case CASE_DIR [--user USER] [--scope system|user] [--repo REPO] [--python PATH] [--port 8770] [--host ::] [--env-file]
Without --env-file it prints the unit; with it, the environment file contents.
scope system (default): a root-installed unit that runs as --user, sandboxed to the case folder.
scope user: a per-user unit (no root needed); runs as the installing user, starts at login or, with `loginctl enable-linger`, at boot.
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def render_unit(user, repo, case, python, scope="system"):
    if scope not in ("system", "user"):
        raise ValueError("scope must be system or user")
    need = [("repo", repo), ("case", case), ("python", python)] + ([("user", user)] if scope == "system" else [])
    for name, v in need:
        if not v or any(c in str(v) for c in "\n\r@ "):
            raise ValueError(f"{name} must be set and contain no spaces, newlines or '@' (got {v!r})")
    text = (ROOT / "packaging" / "systemd" / ("public-records-toolkit-ui.service.in" if scope == "system" else "public-records-toolkit-ui.user.service.in")).read_text()
    try:
        uhome = Path(f"~{user}").expanduser() if user else None
    except RuntimeError:
        uhome = Path("/home") / user
    data = str(uhome / ".local" / "share" / "public-records-toolkit") if uhome else ""        # the browser service's saved logins and captures (Settings > Browser capture)
    for k, v in {"@USER@": user or "", "@REPO@": str(repo), "@CASE@": str(case), "@DATA@": data, "@PYTHON@": python}.items():
        text = text.replace(k, v)
    return text

def render_env(case, host, port):
    return f"# Settings for public-records-toolkit-ui.service. Restart the service after editing.\nPRT_CASE={case}\nPRT_HOST={host}\nPRT_PORT={port}\n# PRT_ALLOWED_HOSTS=dps-tools.lan,tools.example\n"

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--user", default=""); ap.add_argument("--case", required=True)
    ap.add_argument("--scope", default="system", choices=["system", "user"])
    ap.add_argument("--repo", default=str(ROOT)); ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--port", default="8770"); ap.add_argument("--host", default="::")
    ap.add_argument("--env-file", action="store_true")
    a = ap.parse_args()
    print(render_env(a.case, a.host, a.port) if a.env_file else render_unit(a.user, a.repo, a.case, a.python, a.scope), end="")

if __name__ == "__main__":
    main()
