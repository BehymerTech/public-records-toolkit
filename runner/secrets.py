"""API tokens for connectors that need one (for example a free CourtListener token).

A connector declares what it reads in its manifest:
    secrets:
      - {name: COURTLISTENER_API_TOKEN, label: CourtListener API token, help_url: https://www.courtlistener.com/help/api/rest/, required: true}
The value is stored in <case>/secrets/secrets.yaml (folder 0700, file 0600), never in config/ (so it is not in a backup, a saved connector or any
page), and handed to that connector only, as an environment variable of that name. Only names a connector declares can be stored. An environment
variable of the same name on the server is the fallback. The web page can set or clear a token but never reads one back."""
import os, re, tempfile
from pathlib import Path
import yaml

NAME = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")

def _file(case_dir):
    return Path(case_dir) / "secrets" / "secrets.yaml"

def _read(case_dir):
    f = _file(case_dir)
    try:
        d = yaml.safe_load(f.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {k: str(v) for k, v in d.items() if isinstance(k, str) and NAME.match(k) and str(v).strip()} if isinstance(d, dict) else {}

def _write(case_dir, d):
    f = _file(case_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(f.parent, 0o700)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".s-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as fh:
            yaml.safe_dump(d, fh, sort_keys=True)
        os.replace(tmp, f)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise

def declared(specs):
    """{NAME: {label, help_url, required, used_by: [connector ids]}} across every connector."""
    out = {}
    for sid, spec in specs.items():
        for s in spec.get("secrets") or []:
            e = out.setdefault(s["name"], {"name": s["name"], "label": s.get("label", s["name"]), "help_url": s.get("help_url", ""), "required": bool(s.get("required")), "used_by": []})
            e["used_by"].append(sid)
    return out

def status(case_dir, specs):
    stored = _read(case_dir)
    rows = []
    for name, e in sorted(declared(specs).items()):
        rows.append({**e, "set": name in stored or bool(os.environ.get(name, "").strip()), "source": "stored" if name in stored else "server environment" if os.environ.get(name, "").strip() else "none"})
    return rows

def put(case_dir, specs, name, value):
    if name not in declared(specs):
        raise ValueError("no connector uses that token")
    value = str(value or "").strip()
    if not value or len(value) > 500 or re.search(r"\s", value):
        raise ValueError("a token is one string without spaces, up to 500 characters")
    d = _read(case_dir); d[name] = value; _write(case_dir, d)

def clear(case_dir, specs, name):
    if name not in declared(specs):
        raise ValueError("no connector uses that token")
    d = _read(case_dir); d.pop(name, None); _write(case_dir, d)

def env_for(case_dir, spec):
    """Environment for one connector run: the server's, plus any token this connector declares (a stored one wins over the server's)."""
    env = dict(os.environ)
    stored = _read(case_dir)
    for s in spec.get("secrets") or []:
        if s["name"] in stored:
            env[s["name"]] = stored[s["name"]]
    return env

def missing_required(case_dir, spec):
    stored = _read(case_dir)
    return [s for s in spec.get("secrets") or [] if s.get("required") and s["name"] not in stored and not os.environ.get(s["name"], "").strip()]
