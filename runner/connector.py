"""Load and validate a connector folder (see docs/contracts/connector.md)."""
import re
from pathlib import Path
import yaml

REQUIRED = ("id", "jurisdiction", "title", "tier", "sensitivity", "fetch", "emits")
SENSITIVITY = {"normal", "restricted"}

def load(connector_dir):
    d = Path(connector_dir)
    spec = yaml.safe_load((d / "connector.yaml").read_text())
    missing = [k for k in REQUIRED if k not in spec]
    if missing:
        raise ValueError(f"{d}: connector.yaml missing {missing}")
    if spec["sensitivity"] not in SENSITIVITY:
        raise ValueError(f"{d}: sensitivity must be one of {sorted(SENSITIVITY)}")
    if spec.get("kind", "source") not in ("source", "transform", "job"):
        raise ValueError(f"{d}: kind must be source (default), transform or job")
    for s in spec.get("secrets") or []:
        if not isinstance(s, dict) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", str(s.get("name", ""))):
            raise ValueError(f"{d}: each secret needs a NAME in capitals, such as COURTLISTENER_API_TOKEN")
    spec["_dir"] = d
    spec["_allowed_facts"] = {(f["entity_type"], f["field"]) for f in (spec["emits"].get("facts") or [])}
    return spec
