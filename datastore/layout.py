"""Where things live inside a case workspace. Standard library only.

Two evidence layouts are supported, so existing workspaces need no restructuring:
  <case>/evidence/items/            the toolkit's own layout
  <case>/investigation/evidence/items/   the layout used by earlier workspaces
The first one that exists wins; a new workspace gets the toolkit layout.
"""
from pathlib import Path

EVIDENCE_LAYOUTS = ("evidence/items", "investigation/evidence/items")

def evidence_items_dir(case_dir):
    case_dir = Path(case_dir)
    for rel in EVIDENCE_LAYOUTS:
        if (case_dir / rel).is_dir():
            return case_dir / rel
    return case_dir / EVIDENCE_LAYOUTS[0]

def db_path(case_dir):
    return Path(case_dir) / "datastore" / "case.db"
