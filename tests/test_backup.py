import datetime, shutil, sqlite3, sys, tempfile, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import config, run as runner, schedule

CONN = ROOT / "connectors"
BACKUP = CONN / "tools" / "backup"

class Backup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.case = self.tmp / "case"
        shutil.copytree(ROOT / "examples" / "sample-case", self.case)
        ingest.build(self.case, self.case / "datastore" / "case.db")
        (self.case / "photos").mkdir(exist_ok=True); (self.case / "photos" / "p.txt").write_text("photo")
        (self.case / "config").mkdir(exist_ok=True); (self.case / "config" / "tags.yaml").write_text("tags: []\n")
    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_backup_copies_database_config_and_photos_and_the_copy_is_usable(self):
        out = runner.run_job(BACKUP, self.case, {})
        d = Path(out["path"])
        self.assertTrue(d.name.startswith("backup-") and d.parent == self.case.resolve() / "backups")
        def n(p):
            con = sqlite3.connect(p)
            try: return con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
            finally: con.close()
        self.assertEqual(n(d / "case.db"), n(self.case / "datastore" / "case.db"))
        self.assertEqual(((d / "photos" / "p.txt").read_text(), (d / "config" / "tags.yaml").exists(), (d / "BACKUP.txt").exists()), ("photo", True, True))
        self.assertFalse((d / "evidence").exists())                                  # evidence is large and only copied when asked for
        self.assertFalse(list((self.case / "backups").glob(".partial-*")))

    def test_only_the_newest_copies_are_kept_and_foreign_folders_are_never_touched(self):
        root = self.case / "backups"; (root / "my-notes").mkdir(parents=True); (root / "backup-old-notes.txt").write_text("keep me")
        names = []
        for _ in range(4):
            names.append(Path(runner.run_job(BACKUP, self.case, {"keep": "3"})["path"]).name); time.sleep(1.05)
        left = sorted(p.name for p in root.iterdir() if p.name.startswith("backup-2"))
        self.assertEqual(left, sorted(names)[1:])                                    # three newest, the first was removed
        self.assertTrue((root / "my-notes").is_dir() and (root / "backup-old-notes.txt").exists())

    def test_choices_are_checked(self):
        for bad in ({"include": "config"}, {"include": "database,secrets"}, {"dest": "datastore/inside"}):
            with self.assertRaises(runner.ConnectorError):
                runner.run_job(BACKUP, self.case, bad)
        out = runner.run_job(BACKUP, self.case, {"dest": str(self.tmp / "other-disk"), "include": "database"})
        self.assertTrue((Path(out["path"]) / "case.db").exists() and not (Path(out["path"]) / "photos").exists())

    def test_a_saved_config_runs_as_a_job_and_nightly_time_is_honoured(self):
        specs = config.discover(CONN)
        config.save(self.case, specs, "backup-nightly", "tool-backup", {"keep": "3"}, "daily", "02:00")
        cfg = config.load(self.case, "backup-nightly")
        self.assertEqual((cfg["schedule"], cfg["at"]), ("daily", "02:00"))
        out = runner.run_config(self.case, "backup-nightly", CONN)
        self.assertIn("keeping 1 of 3", out["summary"])
        for bad_schedule, at in (("weekly", "02:00"), ("daily", "2am")):
            with self.assertRaises(config.ConfigError):
                config.save(self.case, specs, "x", "tool-backup", {}, bad_schedule, at)

    def test_next_run_is_the_next_two_oclock_after_the_last_good_run(self):
        local = datetime.datetime(2026, 12, 10, 2, 0, 10).astimezone()
        done = local.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        spec = config.discover(CONN)["tool-backup"]
        cfg = {"name": "b", "connector": "tool-backup", "schedule": "daily", "at": "02:00"}
        runs = [{"config": "b", "status": "done", "finished": done}]
        at = lambda d: schedule.status_of(cfg, spec, runs, d.astimezone(datetime.timezone.utc))
        self.assertFalse(at(local.replace(hour=23, minute=0))["due"])               # that evening: not yet
        self.assertFalse(at(local + datetime.timedelta(hours=23))["due"])          # 01:00 the next day: still not
        self.assertTrue(at(local + datetime.timedelta(hours=24))["due"])           # 02:00 the next day: due
        self.assertEqual(schedule.status_of({**cfg, "at": ""}, spec, runs, local + datetime.timedelta(hours=23, minutes=59))["due"], False)

if __name__ == "__main__":
    unittest.main()


class BackupLinks(unittest.TestCase):
    def test_unchanged_files_are_linked_to_the_previous_backup_and_edits_never_reach_old_backups(self):
        import os
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        ev = case / "investigation" / "evidence" / "items" / "EV-9999-test"; (ev / "originals").mkdir(parents=True)
        (ev / "originals" / "a.txt").write_text("original A"); (ev / "originals" / "b.txt").write_text("original B")
        first = Path(runner.run_job(BACKUP, case, {"include": "database,evidence"})["path"]); time.sleep(1.05)
        (ev / "originals" / "b.txt").write_text("edited B!!")                                  # an in-place edit of one live file
        out = runner.run_job(BACKUP, case, {"include": "database,evidence"}); second = Path(out["path"])
        rel = Path("evidence/items/EV-9999-test/originals")
        self.assertEqual((first / rel / "a.txt").stat().st_ino, (second / rel / "a.txt").stat().st_ino)        # unchanged: one copy on disk
        self.assertNotEqual((first / rel / "b.txt").stat().st_ino, (second / rel / "b.txt").stat().st_ino)
        self.assertEqual(((first / rel / "b.txt").read_text(), (second / rel / "b.txt").read_text()), ("original B", "edited B!!"))
        self.assertNotEqual((case / "investigation/evidence/items/EV-9999-test/originals/a.txt").stat().st_ino, (second / rel / "a.txt").stat().st_ino)   # never linked to the live case
        self.assertGreaterEqual(out["files_linked"], 1)
        shutil.rmtree(first)                                                                    # pruning the older backup leaves the newer one whole
        self.assertEqual((second / rel / "a.txt").read_text(), "original A")
