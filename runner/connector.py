"""Load and validate a connector folder (see docs/contracts/connector.md)."""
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
    spec["_dir"] = d
    spec["_allowed_facts"] = {(f["entity_type"], f["field"]) for f in (spec["emits"].get("facts") or [])}
    return spec
