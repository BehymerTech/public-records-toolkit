import json, shutil, sys, tempfile, types, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore import ingest
from runner import pipeline
from ui.api import activity

class Activity(unittest.TestCase):
    def test_log_merges_runs_dropbox_files_and_direct_connector_items(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        (case / "runs").mkdir(); (case / "runs" / "runs.jsonl").write_text(
            json.dumps({"id": "a1", "config": "example-weekly", "status": "done", "started": "2026-01-02T03:00:00Z", "finished": "2026-01-02T03:00:05Z", "result": {"ev_id": "EV-0001", "facts": 2}, "error": None}) + "\n" +
            json.dumps({"id": "a2", "config": "example-bad", "status": "error", "started": "2026-01-03T03:00:00Z", "finished": "2026-01-03T03:00:01Z", "result": None, "error": "boom"}) + "\n")
        pipeline.ensure_folders(case)
        pipeline.event(case, pipeline="pdf-dropbox", file="memo.pdf", sha="x" * 64, stage="*", status="done", ev_id="EV-0002")
        routes = {}
        class R:
            def add(self, m, pat, fn): routes[pat] = fn
        ctx = types.SimpleNamespace(case_dir=case)
        activity.register(R(), ctx)
        s, d = routes[r"/api/activity"](ctx, None, None, {})
        kinds = {(r["kind"], r["what"], r["status"]) for r in d["rows"]}
        self.assertIn(("Connector run", "example-weekly", "done"), kinds)
        self.assertIn(("Connector run", "example-bad", "error"), kinds)
        self.assertIn(("Dropbox", "memo.pdf", "done"), kinds)
        self.assertEqual(d["rows"][0]["what"], "memo.pdf" if d["rows"][0]["when"] > "2026-01-03T03:00:01Z" else d["rows"][0]["what"])
        s, e = routes[r"/api/activity"](ctx, None, None, {"status": "error"})
        self.assertEqual([r["what"] for r in e["rows"]], ["example-bad"])

    def test_the_dashboard_counts_what_needs_the_investigator(self):
        import datetime
        from datastore import store, aiqueue
        from ui.api import dashboard
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        case = tmp / "case"; shutil.copytree(ROOT / "examples" / "sample-case", case)
        ingest.build(case, case / "datastore" / "case.db")
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        (case / "runs").mkdir(); (case / "runs" / "runs.jsonl").write_text(
            json.dumps({"id": "b1", "config": "recent-bad", "status": "error", "finished": now, "error": "boom"}) + "\n" +
            json.dumps({"id": "b2", "config": "old-bad", "status": "error", "finished": "2020-01-01T00:00:00Z", "error": "boom"}) + "\n" +
            json.dumps({"id": "b3", "config": "fixed", "status": "error", "finished": now, "error": "boom"}) + "\n" +
            json.dumps({"id": "b4", "config": "fixed", "status": "done", "finished": now}) + "\n" +
            json.dumps({"id": "b5", "config": "removed", "status": "error", "finished": now, "error": "boom"}) + "\n")
        cfg = case / "config" / "connectors"; cfg.mkdir(parents=True, exist_ok=True)
        for name in ("recent-bad", "old-bad", "fixed"):
            (cfg / f"{name}.yaml").write_text("connector: example\n")
        con = store.connect(case / "datastore" / "case.db")
        t = aiqueue.add_task(con, "Review it", "Read it", ref="DOC-X1")
        con.execute("UPDATE actions SET review_state='needed', ai_result='done' WHERE id=?", (t,)); con.commit(); con.close()
        routes = {}
        class R:
            def add(self, m, pat, fn): routes[pat] = fn
        ctx = types.SimpleNamespace(case_dir=case, db_path=case / "datastore" / "case.db")
        dashboard.register(R(), ctx)
        s, d = routes[r"/api/dashboard"](ctx, None, None, {})
        self.assertEqual((d["needs"]["ai_review"], d["needs"]["failed_runs"]), (1, 1))      # recent-bad only: old-bad is too old, fixed ran again, removed is gone
        from ui.api import activity as act
        act.register(R(), ctx)
        s, a = routes[r"/api/activity"](ctx, None, None, {"status": "still-failing"})
        self.assertEqual([r["what"] for r in a["rows"]], ["recent-bad", "old-bad"])          # the filter shows every age
        self.assertIn("triage_you", d["needs"]); self.assertIn("new_findings", d["needs"])

if __name__ == "__main__":
    unittest.main()
