"""API tokens for connectors that need one (for example a free CourtListener token).

A connector declares what it reads in its manifest:
    secrets:
      - {name: COURTLISTENER_API_TOKEN, label: CourtListener API token, help_url: https://www.courtlistener.com/help/api/rest/, required: true}
The value is stored in <case>/secrets/secrets.yaml (folder 0700, file 0600), never in config/ (so it is not in a backup, a saved connector or any
page), and handed to that connector only, as an environment variable of that name. Only names a connector declares can be stored. An environment
variable of the same name on the server is the fallback. The web page can set or clear a token but never reads one back.

A connector can instead declare `credentials:` (same fields): a password that belongs to one saved config, not to the case, because a case
may have several configs of that connector, each with its own account (the Nextcloud inbox: one app password per folder or account). It is
entered on that config's form on the Connectors page, stored in <case>/secrets/configs/<config name>.yaml (same protection), handed to that
config's runs only, and never listed under Settings, API tokens."""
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

def _cfile(case_dir, config_name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}", str(config_name or "")):
        raise ValueError("bad config name")
    return Path(case_dir) / "secrets" / "configs" / f"{config_name}.yaml"

def _cread(case_dir, config_name):
    try:
        d = yaml.safe_load(_cfile(case_dir, config_name).read_text()) or {}
    except (OSError, yaml.YAMLError, ValueError):
        return {}
    return {k: str(v) for k, v in d.items() if isinstance(k, str) and NAME.match(k) and str(v).strip()} if isinstance(d, dict) else {}

def _cwrite(case_dir, config_name, d):
    f = _cfile(case_dir, config_name)
    f.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(f.parent.parent, 0o700); os.chmod(f.parent, 0o700)
    if not d:
        f.unlink(missing_ok=True); return
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".s-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as fh:
            yaml.safe_dump(d, fh, sort_keys=True)
        os.replace(tmp, f)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise

def config_set(case_dir, config_name):
    """Names of the credentials stored for one config (never their values)."""
    return sorted(_cread(case_dir, config_name))

def config_put(case_dir, spec, config_name, name, value):
    if name not in {c["name"] for c in spec.get("credentials") or []}:
        raise ValueError(f"{spec['id']} has no credential {name}")
    value = str(value or "").strip()
    if not value or len(value) > 500 or re.search(r"\s", value):
        raise ValueError("a password here is one string without spaces, up to 500 characters")
    d = _cread(case_dir, config_name); d[name] = value; _cwrite(case_dir, config_name, d)

def config_clear(case_dir, config_name, name=None):
    """Forget one credential of a config, or all of them (name None)."""
    d = _cread(case_dir, config_name)
    if name is None:
        d = {}
    else:
        d.pop(name, None)
    _cwrite(case_dir, config_name, d)

def env_for(case_dir, spec, config_name=None):
    """Environment for one connector run: the server's, plus any token this connector declares (a stored one wins over the server's), plus,
    for a saved config's run, that config's own credentials."""
    env = dict(os.environ)
    stored = _read(case_dir)
    for s in spec.get("secrets") or []:
        if s["name"] in stored:
            env[s["name"]] = stored[s["name"]]
    if config_name:                                  # a saved config's run: its credentials come from that config alone, never from the server
        for c in spec.get("credentials") or []:
            env.pop(c["name"], None)
        own = _cread(case_dir, config_name)
        for c in spec.get("credentials") or []:
            if c["name"] in own:
                env[c["name"]] = own[c["name"]]
    return env

def missing_required(case_dir, spec, config_name=None):
    """Required tokens not set, and, for a saved config, required credentials that config does not have. A run with no config (a test's
    direct call) is not checked for credentials: the connector says what it lacks."""
    stored = _read(case_dir)
    out = [s for s in spec.get("secrets") or [] if s.get("required") and s["name"] not in stored and not os.environ.get(s["name"], "").strip()]
    if config_name:
        own = _cread(case_dir, config_name)
        out += [{**c, "credential": True} for c in spec.get("credentials") or [] if c.get("required") and c["name"] not in own]
    return out
