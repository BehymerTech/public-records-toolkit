import datetime, json, shutil, sys, tempfile, unittest
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from runner import config, schedule
from datastore import store

CONNECTORS = ROOT / "connectors"
FIXTURE = str(CONNECTORS / "oh" / "educator-core" / "fixtures" / "profile-ZZ0000011.json")
T0 = datetime.datetime(2026, 12, 10, 12, 0, 0, tzinfo=datetime.timezone.utc)
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")

class Schedule(unittest.TestCase):
    def setUp(self):
        self.case = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.case)
        store.connect(self.case / "datastore" / "case.db").close()
        self.specs = config.discover(CONNECTORS)

    def save(self, name, connector="oh-educator-core", schedule_="weekly", **inputs):
        inputs = inputs or {"state_id": "ZZ0000011", "fixture": FIXTURE}
        return config.save(self.case, self.specs, name, connector, inputs, schedule_)

    def runs(self, *rows):
        p = self.case / "runs"; p.mkdir(exist_ok=True)
        (p / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    def status(self, name, now=T0):
        return next(s for s in schedule.statuses(self.case, CONNECTORS, now) if s["name"] == name)

    def test_relative_dates(self):
        d = datetime.date(2026, 12, 10)
        self.assertEqual(schedule.resolve_date("{today}", d), "2026-12-10")
        self.assertEqual(schedule.resolve_date("{today-30d}", d), "2026-11-10")
        self.assertEqual(schedule.resolve_date("{today+2w}", d), "2026-12-24")
        self.assertEqual(schedule.resolve_date("{today-1m}", d), "2026-11-10")
        self.assertEqual(schedule.resolve_date("2025-01-01", d), "2025-01-01")
        self.assertEqual(schedule.resolve_date("{today-x}", d), "{today-x}")

    def test_last_run_token_reads_from_the_last_successful_run_and_falls_back_on_the_first(self):
        spec = {"inputs": [{"name": "since", "type": "date", "initial": "{today-30d}"}]}
        today = datetime.date(2026, 12, 12)
        self.assertEqual(schedule.resolve_inputs({"since": "{last_run}"}, today, spec, ""), {"since": "2026-11-12"})              # first run: the look-back
        self.assertEqual(schedule.resolve_inputs({"since": "{last_run}"}, today, spec, "2026-12-05"), {"since": "2026-12-05"})   # later: since the last run
        self.runs({"id": "a", "config": "c1", "status": "done", "started": "2026-12-01T10:00:00Z"}, {"id": "b", "config": "c1", "status": "error", "started": "2026-12-08T10:00:00Z"},
                  {"id": "c", "config": "other", "status": "done", "started": "2026-12-09T10:00:00Z"})
        self.assertEqual(schedule.last_ok_date(self.case, "c1"), "2026-12-01")                  # a failed run, or another config's run, does not move it
        self.assertEqual(schedule.last_ok_date(self.case, "never"), "")

    def test_courtlistener_default_reads_only_new_cases_and_says_nothing_new_when_none(self):
        spec = self.specs["us-courtlistener"]
        d = next(i for i in spec["inputs"] if i["name"] == "filed_after")
        self.assertTrue(d["since_last_run"]); config.validate_inputs(spec, {"query": "x", "filed_after": "{last_run}"})
        import subprocess, tempfile as tf
        empty = Path(tf.mkdtemp()) / "e.json"; empty.write_text('{"results": [], "count": 0}')
        out = subprocess.run(["python3", str(Path(spec["_dir"]) / "fetch.py")], input=json.dumps({"query": "x", "filed_after": "2026-12-01", "fixture": str(empty)}), capture_output=True, text=True)
        self.assertIn("unchanged", json.loads(out.stdout))

    def test_config_accepts_relative_dates_and_schedule(self):
        saved = config.save(self.case, self.specs, "agenda", "us-boarddocs", {"site": "https://example.org/b/Board.nsf", "committee": "C1", "from": "{today-30d}", "to": "{today+90d}"}, "weekly")
        self.assertEqual(saved["schedule"], "weekly")
        self.assertEqual(config.load(self.case, "agenda")["inputs"]["from"], "{today-30d}")
        with self.assertRaises(config.ConfigError):
            config.save(self.case, self.specs, "bad", "us-boarddocs", {"site": "x", "committee": "C", "from": "{today-xx}", "to": "2026-01-01"})

    def test_minimum_interval_and_unknown_schedule_are_refused(self):
        self.assertEqual(self.save("ok", schedule_="monthly")["schedule"], "monthly")
        with self.assertRaises(config.ConfigError):
            self.save("toooften", schedule_="daily")             # the Ohio profile asks for no more than weekly
        with self.assertRaises(config.ConfigError):
            self.save("weird", schedule_="hourly")

    def test_manual_is_never_due(self):
        self.save("m", schedule_="manual")
        s = self.status("m")
        self.assertEqual((s["schedule"], s["due"], s["next_due"]), ("manual", False, None))

    def test_never_run_is_due_then_waits_one_interval(self):
        self.save("w", schedule_="weekly")
        self.assertTrue(self.status("w")["due"])
        self.runs({"id": "a", "config": "w", "status": "done", "started": iso(T0 - datetime.timedelta(days=3)), "finished": iso(T0 - datetime.timedelta(days=3))})
        s = self.status("w")
        self.assertFalse(s["due"])
        self.assertEqual(s["next_due"], iso(T0 + datetime.timedelta(days=4)))
        self.assertTrue(self.status("w", T0 + datetime.timedelta(days=4, seconds=1))["due"])

    def test_failure_backs_off_then_waits(self):
        self.save("w", schedule_="weekly")
        ok = {"id": "a", "config": "w", "status": "done", "started": iso(T0 - datetime.timedelta(days=8)), "finished": iso(T0 - datetime.timedelta(days=8))}
        bad = lambda i, h: {"id": f"b{i}", "config": "w", "status": "error", "error": "boom", "started": iso(T0 - datetime.timedelta(hours=h)), "finished": iso(T0 - datetime.timedelta(hours=h))}
        self.runs(ok, bad(1, 2))                                      # due since a week ago, but failed 2 hours ago: wait 6 hours
        s = self.status("w")
        self.assertFalse(s["due"]); self.assertEqual(s["next_due"], iso(T0 + datetime.timedelta(hours=4)))
        self.assertEqual((s["last_status"], s["last_error"]), ("error", "boom"))
        self.runs(ok, bad(1, 8))                                      # failed 8 hours ago: due again
        self.assertTrue(self.status("w")["due"])

    def test_blocked_when_connector_unknown(self):
        (self.case / "config" / "connectors").mkdir(parents=True)
        (self.case / "config" / "connectors" / "ghost.yaml").write_text(yaml.safe_dump({"connector": "nope", "schedule": "daily", "inputs": {}}))
        s = self.status("ghost")
        self.assertFalse(s["due"]); self.assertIn("unknown", s["blocked"])

    def test_run_due_runs_only_due_configs_and_logs(self):
        self.save("due", schedule_="weekly"); self.save("manual", schedule_="manual")
        self.assertEqual(schedule.run_due(self.case, CONNECTORS, T0, dry_run=True), [("due", "due")])
        self.assertEqual(schedule.run_due(self.case, CONNECTORS, T0, log=lambda m: None), [("due", "done")])
        rows = schedule.history(self.case)
        self.assertEqual([(r["config"], r["status"], r["trigger"]) for r in rows], [("due", "done", "schedule")])
        self.assertEqual(len(list((self.case / "evidence" / "items").glob("EV-*"))), 1)
        self.assertEqual(schedule.run_due(self.case, CONNECTORS, utcnow_after(rows[0]), log=lambda m: None), [])   # just ran: not due again

    def test_one_failing_source_does_not_stop_the_others(self):
        self.save("bad", schedule_="weekly", state_id="ZZ0000011", fixture="/nonexistent.json"); self.save("good", schedule_="weekly")
        res = dict(schedule.run_due(self.case, CONNECTORS, T0, log=lambda m: None))
        self.assertEqual(res["good"], "done"); self.assertNotEqual(res["bad"], "done")

def utcnow_after(row):
    return schedule.parse_time(row["finished"]) + datetime.timedelta(minutes=5)


class Scaffold(unittest.TestCase):
    def test_new_connector_runs_end_to_end(self):
        import subprocess
        from runner import run as runner
        tmp = Path(tempfile.mkdtemp()); case = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp); self.addCleanup(shutil.rmtree, case)
        out = subprocess.run([sys.executable, str(ROOT / "tools" / "new_connector.py"), "us-zz", "demo-agendas", "Demo agendas", "--out", str(tmp)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        d = tmp / "zz" / "demo-agendas"
        res = runner.run(d, case, {"from": "2025-03-01", "to": "2025-03-31", "fixture": str(d / "fixtures" / "sample.json")})
        self.assertEqual((res["ev_id"], res["board_notes"]), ("EV-0001", 2))
        again = subprocess.run([sys.executable, str(ROOT / "tools" / "new_connector.py"), "us-zz", "demo-agendas", "x", "--out", str(tmp)], capture_output=True, text=True)
        self.assertNotEqual(again.returncode, 0)                                  # never overwrites
        bad = subprocess.run([sys.executable, str(ROOT / "tools" / "new_connector.py"), "US", "Bad Name", "x", "--out", str(tmp)], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
