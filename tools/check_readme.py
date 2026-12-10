#!/usr/bin/env python3
"""Fail if the top-level README has drifted from the repository. Standard library only.
Checks: every top-level directory, every datastore/runner/ui/tools module and UI page and every connector is named in the README,
and the README has at least two mermaid diagrams (data flow and data model)."""
import re, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
readme = (root / "README.md").read_text()
missing = []
for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
    if f"`{d.name}/`" not in readme:
        missing.append(f"directory {d.name}/")
for pattern in ("datastore/*.py", "runner/*.py", "ui/*.py", "ui/api/*.py", "ui/static/pages/*.js", "ui/static/*.js", "ui/static/*.css", "tools/*.py", "packaging/systemd/*", "connectors/**/connector.yaml"):
    for p in sorted(root.glob(pattern)):
        if p.name == "__init__.py":
            continue
        key = p.parent.name if p.name == "connector.yaml" else p.name
        if key not in readme:
            missing.append(f"{p.relative_to(root)}")
if len(re.findall(r"```mermaid", readme)) < 2:
    missing.append("at least two mermaid diagrams")
if missing:
    print("README is out of date; add:", *missing, sep="\n  - ")
    sys.exit(1)
print("README check passed")
