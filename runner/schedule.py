"""Scheduled connector runs. Standard library plus PyYAML.

A saved config can say how often it should run:

    # <case>/config/connectors/board-agendas.yaml
    connector: us-boarddocs
    schedule: weekly            # manual (default) | often | daily | weekly | monthly
    inputs: {site: ..., committee: ..., from: "{today-30d}", to: "{today+90d}"}

Date inputs may be relative so a scheduled run always asks for a current window: {today}, {today-30d}, {today+2w}, {today-1m}
(d = days, w = weeks, m = 30 days). A connector can declare how often its source should be asked in connector.yaml:

    polling: {recommended: weekly, minimum: daily}

A config may not poll more often than the connector's minimum (default: daily). `often` (at every scheduler check, about every
10 minutes) is only for job connectors that read the investigator's own storage and declare `minimum: often`, such as tool-nextcloud-inbox;
a public source never runs more often than daily. An `often` run that found nothing to do (its result says quiet) is not added to the
run history: it is kept in runs/quiet.json, one line per config, so the history is not filled with empty checks. Restricted
connectors are never scheduled: they need a person to accept their terms each time.

Nothing runs by itself unless something calls run_due(): the web server does it every few minutes while it is up (unless started
with --no-scheduler), and you can run it from cron or a systemd timer instead:

    python3 -m runner.schedule CASE_DIR [--dry-run]

A failed run is retried after 6 hours, then 12, then 24 (an `often` run: after 15 minutes, then 1 hour, then 2), and never sooner than
the next scheduled time would be; the failure shows in the run history and on the Connectors page.
"""
import argparse, datetime, json, re, sys
from pathlib import Path

from . import config, connector

INTERVALS = {"often": datetime.timedelta(minutes=5), "daily": datetime.timedelta(days=1), "weekly": datetime.timedelta(days=7), "monthly": datetime.timedelta(days=30)}
SCHEDULES = ("manual",) + tuple(INTERVALS)
RANK = {"manual": 0, "monthly": 1, "weekly": 2, "daily": 3, "often": 4}        # higher = more often
BACKOFF = (6, 12, 24)                                              # hours after the 1st, 2nd, 3rd and later failed attempt
BACKOFF_OFTEN = (0.25, 1, 2)                                       # the same for an `often` run (hours)
TOKEN = re.compile(r"^\{today(?:([+-])(\d{1,4})([dwm]))?\}$")

def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)

def parse_time(s):
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None

def resolve_date(value, today=None):
    """'{today-30d}' -> '2026-11-09'. Anything else is returned unchanged."""
    m = TOKEN.match(str(value).strip())
    if not m:
        return value
    today = today or utcnow().date()
    if not m.group(1):
        return today.isoformat()
    n = int(m.group(2)) * {"d": 1, "w": 7, "m": 30}[m.group(3)]
    return (today + datetime.timedelta(days=n if m.group(1) == "+" else -n)).isoformat()

def last_ok_date(case_dir, name):
    """The date (UTC) the config last finished a run that worked, or '' when it never has. A failed run does not count, so a failure is retried over the same window."""
    if not (case_dir and name):
        return ""
    ok = [j for j in history(case_dir) if j.get("config") == name and j.get("status") == "done"]
    return (ok[-1].get("started") or "")[:10] if ok else ""

def resolve_inputs(inputs, today=None, spec=None, last=""):
    """Relative dates become real dates. {last_run} becomes the date of the config's last successful run (`last`), or, on the first run (or a one-off run, which has no
    history), the input's own `initial` look-back from the connector's definition (default 90 days)."""
    out = {}
    decl = {i["name"]: i for i in (spec or {}).get("inputs") or []}
    for k, v in (inputs or {}).items():
        if str(v).strip() == "{last_run}":
            v = last or decl.get(k, {}).get("initial") or "{today-90d}"
        out[k] = resolve_date(v, today)
    return out

def polling(spec):
    p = spec.get("polling") or {}
    rec, mn = p.get("recommended", "weekly"), p.get("minimum", "daily")
    return {"recommended": rec if rec in INTERVALS else "weekly", "minimum": mn if mn in INTERVALS else "daily"}

def check_schedule(spec, schedule):
    """Raise ConfigError unless this schedule is allowed for this connector."""
    if schedule not in SCHEDULES:
        raise config.ConfigError(f"schedule must be one of {', '.join(SCHEDULES)}")
    if schedule != "manual" and spec.get("kind") == "manual":
        raise config.ConfigError("a person captures this source by hand, so it cannot run on a schedule")
    if schedule != "manual":
        if schedule == "often" and spec.get("kind") != "job":
            raise config.ConfigError("only a job that reads your own storage (such as the Nextcloud inbox) may run at every check")
        if spec["sensitivity"] == "restricted":
            raise config.ConfigError("restricted connectors cannot be scheduled: a person must accept their terms each time")
        if RANK[schedule] > RANK[polling(spec)["minimum"]]:
            raise config.ConfigError(f"{spec['id']} should not be asked more often than {polling(spec)['minimum']} (its source asks for that)")

def check_at(schedule, at):
    """A time of day ("02:00", local time) is allowed only for daily runs."""
    if schedule != "daily":
        raise config.ConfigError("a time of day can only be set for daily runs")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        raise config.ConfigError("the time of day looks like 02:00 (24-hour, this computer's local time)")

def next_slot(after, at):
    """The first HH:MM (local time) strictly after `after`, as a UTC time."""
    local = after.astimezone()
    h, m = int(at[:2]), int(at[3:])
    cand = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if cand <= local:
        cand += datetime.timedelta(days=1)
    return cand.astimezone(datetime.timezone.utc)

def quiet_path(case_dir):
    return Path(case_dir) / "runs" / "quiet.json"

def history(case_dir):
    """Every run, oldest first: runs/runs.jsonl plus the latest quiet `often` check of each config (runs/quiet.json)."""
    p = Path(case_dir) / "runs" / "runs.jsonl"
    rows = {}
    try:
        for j in (json.loads(quiet_path(case_dir).read_text()) or {}).values():
            if isinstance(j, dict) and j.get("id"):
                rows[j["id"]] = j
    except (OSError, ValueError, AttributeError):
        pass
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                j = json.loads(line)
                rows[j["id"]] = j
            except (ValueError, KeyError):
                pass
    return sorted(rows.values(), key=lambda j: j.get("started", ""))

def status_of(cfg, spec, runs, now=None, case_dir=None):
    """Schedule state for one config: when it last ran, whether that worked, and when it is next due."""
    now = now or utcnow()
    schedule = cfg.get("schedule", "manual")
    mine = [j for j in runs if j.get("config") == cfg["name"] and j.get("status") in ("done", "error")]
    last = mine[-1] if mine else None
    ok = [j for j in mine if j["status"] == "done"]
    out = {"name": cfg["name"], "connector": cfg["connector"], "schedule": schedule, "at": cfg.get("at") or "", "last_run": last and (last.get("finished") or last.get("started")),
           "last_status": last and last["status"], "last_error": last and last.get("error"), "last_ok": ok and (ok[-1].get("finished") or ok[-1].get("started")) or None,
           "next_due": None, "due": False, "blocked": None}
    if schedule == "manual":
        return out
    if spec is None:
        out["blocked"] = "unknown connector"
        return out
    try:
        check_schedule(spec, schedule)
    except config.ConfigError as e:
        out["blocked"] = str(e)
        return out
    if case_dir is not None and not (cfg.get("inputs") or {}).get("fixture"):
        from . import secrets
        absent = secrets.missing_required(case_dir, spec, cfg["name"])
        if absent:                                                  # waiting for a token is not a failure: do not run, do not back off
            out["blocked"] = f"waiting for the {absent[0].get('label', absent[0]['name'])} ({'enter it on this config' if absent[0].get('credential') else 'Settings, API tokens'})"
            return out
    interval = INTERVALS[schedule]
    base = parse_time(out["last_ok"]) if out["last_ok"] else None
    at = cfg.get("at") or ""
    if at and schedule == "daily" and base:                            # nightly at a set time: the next slot after the last good run
        due_at = next_slot(base, at)
    else:
        due_at = (base + interval) if base else now
    fails = 0
    for j in reversed(mine):                                        # consecutive failures since the last success
        if j["status"] == "done":
            break
        fails += 1
    if fails:
        t = parse_time(last.get("finished") or last.get("started"))
        back = BACKOFF_OFTEN if schedule == "often" else BACKOFF
        due_at = max(due_at if base else now, (t or now) + datetime.timedelta(hours=back[min(fails, len(back)) - 1]))
    out["next_due"] = due_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    out["due"] = due_at <= now
    return out

def statuses(case_dir, connectors_root, now=None):
    specs = config.discover(connectors_root)
    runs = history(case_dir)
    return [status_of(c, specs.get(c["connector"]), runs, now, case_dir) for c in config.list_configs(case_dir)]

def due_configs(case_dir, connectors_root, now=None):
    return [s["name"] for s in statuses(case_dir, connectors_root, now) if s["due"]]

def run_due(case_dir, connectors_root, now=None, dry_run=False, log=print):
    """Run every config that is due, one at a time, appending to the run history. Returns a list of (name, outcome)."""
    from . import run as runner
    out = []
    for name in due_configs(case_dir, connectors_root, now):
        if dry_run:
            out.append((name, "due")); continue
        job = {"id": __import__("uuid").uuid4().hex[:12], "config": name, "status": "running", "started": utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
               "finished": None, "result": None, "error": None, "trigger": "schedule"}
        try:
            job["result"] = runner.run_config(case_dir, name, connectors_root, False)
            job["status"] = "done"
        except Exception as e:                                       # one bad source must not stop the others
            job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"
        job["finished"] = utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        record(case_dir, job)
        out.append((name, job["status"] if job["status"] == "done" else job["error"]))
        log(f"{name}: {out[-1][1]}")
    return out

def record(case_dir, job):
    """Append a finished run to runs/runs.jsonl; a quiet run (its result says quiet: nothing found, nothing done) replaces that config's
    line in runs/quiet.json instead, so checks every few minutes do not fill the history."""
    p = Path(case_dir) / "runs" / "runs.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    if job.get("status") == "done" and isinstance(job.get("result"), dict) and job["result"].get("quiet"):
        q = quiet_path(case_dir)
        try:
            d = json.loads(q.read_text())
            d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            d = {}
        d[job["config"]] = {**job, "id": "quiet-" + job["config"]}
        tmp = q.with_suffix(".tmp"); tmp.write_text(json.dumps(d)); tmp.replace(q)
        return
    with open(p, "a") as f:
        f.write(json.dumps(job) + "\n")

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("case_dir")
    ap.add_argument("--connectors", default=str(Path(__file__).resolve().parents[1] / "connectors"))
    ap.add_argument("--dry-run", action="store_true", help="list what is due without running it")
    ap.add_argument("--status", action="store_true", help="show every config's schedule and next run")
    a = ap.parse_args()
    if a.status:
        for s in statuses(a.case_dir, a.connectors):
            print(f"{s['name']:<28} {s['schedule']:<8} last {s['last_run'] or 'never':<21} next {s['next_due'] or '-':<21}{' DUE' if s['due'] else ''}{'  ' + s['blocked'] if s['blocked'] else ''}")
        return 0
    res = run_due(a.case_dir, a.connectors, dry_run=a.dry_run)
    print(f"{len(res)} due" if a.dry_run else f"{len(res)} run")
    return 1 if any(o not in ("done", "due") for _, o in res) else 0

if __name__ == "__main__":
    sys.exit(main())
