#!/usr/bin/env python3
"""Render the systemd unit and its environment file from the templates in packaging/systemd/. Standard library only.

usage: render_systemd_unit.py --user USER --case CASE_DIR [--repo REPO] [--python PATH] [--port 8770] [--host ::] [--env-file]
Without --env-file it prints the unit; with it, the /etc/default/public-records-toolkit-ui contents.
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def render_unit(user, repo, case, python):
    for name, v in (("user", user), ("repo", repo), ("case", case), ("python", python)):
        if not v or any(c in str(v) for c in "\n\r@ "):
            raise ValueError(f"{name} must be set and contain no spaces, newlines or '@' (got {v!r})")
    text = (ROOT / "packaging" / "systemd" / "public-records-toolkit-ui.service.in").read_text()
    for k, v in {"@USER@": user, "@REPO@": str(repo), "@CASE@": str(case), "@PYTHON@": python}.items():
        text = text.replace(k, v)
    return text

def render_env(case, host, port):
    return f"# Settings for public-records-toolkit-ui.service. Restart the service after editing.\nPRT_CASE={case}\nPRT_HOST={host}\nPRT_PORT={port}\n# PRT_ALLOWED_HOSTS=dps-tools.lan,tools.example\n"

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--user", required=True); ap.add_argument("--case", required=True)
    ap.add_argument("--repo", default=str(ROOT)); ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--port", default="8770"); ap.add_argument("--host", default="::")
    ap.add_argument("--env-file", action="store_true")
    a = ap.parse_args()
    print(render_env(a.case, a.host, a.port) if a.env_file else render_unit(a.user, a.repo, a.case, a.python), end="")

if __name__ == "__main__":
    main()
