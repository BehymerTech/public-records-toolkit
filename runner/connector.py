"""Load and validate a connector folder (see docs/contracts/connector.md)."""
import re
from pathlib import Path
import yaml

REQUIRED = ("id", "jurisdiction", "title", "tier", "sensitivity", "fetch", "emits")
SENSITIVITY = {"normal", "restricted"}

def load(connector_dir):
    d = Path(connector_dir)
    spec = yaml.safe_load((d / "connector.yaml").read_text())
    manual = spec.get("kind") == "manual"
    missing = [k for k in (REQUIRED if not manual else ("id", "jurisdiction", "title", "tier", "sensitivity")) if k not in spec]
    if missing:
        raise ValueError(f"{d}: connector.yaml missing {missing}")
    if spec["sensitivity"] not in SENSITIVITY:
        raise ValueError(f"{d}: sensitivity must be one of {sorted(SENSITIVITY)}")
    if spec.get("kind", "source") not in ("source", "transform", "job", "manual"):
        raise ValueError(f"{d}: kind must be source (default), transform, job or manual")
    if manual:
        m = spec.get("manual")
        if not isinstance(m, dict) or not str(m.get("url", "")).startswith("https://") or not m.get("why_manual") \
                or not isinstance(m.get("steps"), list) or not m["steps"] or not all(isinstance(s, str) and s.strip() for s in m["steps"]):
            raise ValueError(f"{d}: a manual connector needs manual: {{url (https), why_manual, steps (a list of sentences)}}")
        if m.get("url_input") and m["url_input"] not in {i.get("name") for i in spec.get("inputs") or []}:
            raise ValueError(f"{d}: manual.url_input must name one of the connector's inputs")
        spec.setdefault("fetch", "")
        spec.setdefault("emits", {})
        spec.setdefault("inputs", [])
    for s in (spec.get("secrets") or []) + (spec.get("credentials") or []):
        if not isinstance(s, dict) or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", str(s.get("name", ""))):
            raise ValueError(f"{d}: each secret or credential needs a NAME in capitals, such as COURTLISTENER_API_TOKEN")
    for k in ("purpose", "alternative_to"):                       # optional: one line on what to use it for; the connector this one is a fallback for
        if k in spec and not (isinstance(spec[k], str) and 0 < len(spec[k]) <= 300):
            raise ValueError(f"{d}: {k} must be a short text")
    spec["_dir"] = d
    spec["_allowed_facts"] = {(f["entity_type"], f["field"]) for f in (spec["emits"].get("facts") or [])}
    return spec
