"""Connector instance configs: the YAML files the UI writes and the runner reads. Standard library plus PyYAML.

<case>/config/connectors/<name>.yaml
    connector: us-boarddocs          # the connector id
    schedule: weekly                 # optional: manual (default) | daily | weekly | monthly; see runner/schedule.py
    inputs: {site: ..., committee: ..., from: "{today-30d}", to: "{today+90d}"}   # dates may be relative

Secrets never go in these files. An input of type `secret` is refused; read secrets from environment variables inside the connector.
"""
import re
from pathlib import Path
import yaml
from . import connector

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TOKEN = re.compile(r"^\{(?:today(?:[+-]\d{1,4}[dwm])?|last_run)\}$")           # {last_run}: since this config's last successful run

class ConfigError(ValueError):
    pass

def discover(connectors_root):
    """All connectors under connectors_root, keyed by id."""
    out = {}
    for y in sorted(Path(connectors_root).glob("**/connector.yaml")):
        if "_template" in y.parts:
            continue
        spec = connector.load(y.parent)
        out[spec["id"]] = spec
    return out

def polling_of(spec):
    from . import schedule
    return schedule.polling(spec)

def public_spec(spec):
    return {k: spec.get(k) for k in ("id", "kind", "jurisdiction", "title", "tier", "sensitivity", "inputs", "emits", "rate_limit", "terms_note", "secrets", "credentials", "manual", "purpose", "alternative_to")} | {"polling": polling_of(spec)}

def validate_inputs(spec, inputs):
    declared = {i["name"]: i for i in spec.get("inputs") or []}
    if not isinstance(inputs, dict):
        raise ConfigError("inputs must be an object")
    unknown = sorted(set(inputs) - set(declared))
    if unknown:
        raise ConfigError(f"unknown inputs: {unknown}")
    clean = {}
    for name, d in declared.items():
        v = inputs.get(name)
        empty = v is None or str(v).strip() == ""
        if d.get("type") == "secret":
            raise ConfigError(f"input {name!r} is a secret; secrets are not stored in config files")
        if empty:
            if d.get("required"):
                raise ConfigError(f"missing required input {name!r}")
            continue
        v = str(v).strip()
        if d.get("type") == "text" and len(v) > 5000:
            raise ConfigError(f"input {name!r} is too long (5,000 characters at most)")
        if d.get("type") == "date" and not (DATE.match(v) or TOKEN.match(v)):
            raise ConfigError(f"input {name!r} must be a date (YYYY-MM-DD), a relative date such as {{today-30d}}, or {{last_run}}")
        if d.get("type") == "integer" and not re.fullmatch(r"\d{1,6}", v):
            raise ConfigError(f"input {name!r} must be a whole number")
        clean[name] = v
    return clean

def config_dir(case_dir):
    return Path(case_dir) / "config" / "connectors"

def save(case_dir, specs, name, connector_id, inputs, schedule="manual", at="", credentials=None):
    """Save a config. `credentials` ({NAME: value}) are the connector's per-config passwords: stored in the case's secrets folder
    (runner/secrets.py), never in the config file; an empty value leaves a stored one as it is."""
    if not NAME.match(name or ""):
        raise ConfigError("name must be lowercase letters, digits, - or _ (max 61 chars)")
    if connector_id not in specs:
        raise ConfigError(f"unknown connector {connector_id!r}")
    from . import schedule as sched
    sched.check_schedule(specs[connector_id], schedule)
    at = str(at or "").strip()
    if at:
        sched.check_at(schedule, at)
    clean = validate_inputs(specs[connector_id], inputs)
    from . import secrets
    allowed = {c["name"] for c in specs[connector_id].get("credentials") or []}
    given = {k: str(v).strip() for k, v in (credentials or {}).items() if str(v or "").strip()}
    bad = sorted(set(given) - allowed)
    if bad:
        raise ConfigError(f"{connector_id} takes no credential {bad[0]}")
    for k, v in given.items():
        try:
            secrets.config_put(case_dir, specs[connector_id], name, k, v)
        except ValueError as e:
            raise ConfigError(str(e))
    d = config_dir(case_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(yaml.safe_dump({"connector": connector_id, "schedule": schedule, **({"at": at} if at else {}), "inputs": clean}, sort_keys=False))
    return {"name": name, "connector": connector_id, "schedule": schedule, "at": at, "inputs": clean, "credentials_set": secrets.config_set(case_dir, name)}

def load(case_dir, name):
    if not NAME.match(name or ""):
        raise ConfigError("bad config name")
    p = config_dir(case_dir) / f"{name}.yaml"
    if not p.exists():
        raise FileNotFoundError(name)
    d = yaml.safe_load(p.read_text()) or {}
    from . import secrets
    return {"name": name, "connector": d.get("connector", ""), "schedule": d.get("schedule", "manual"), "at": str(d.get("at") or ""), "inputs": d.get("inputs") or {},
            "credentials_set": secrets.config_set(case_dir, name)}

def list_configs(case_dir):
    d = config_dir(case_dir)
    return [load(case_dir, p.stem) for p in sorted(d.glob("*.yaml")) if NAME.match(p.stem)] if d.exists() else []
