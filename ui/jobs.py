"""Background connector runs for the UI. One run at a time (evidence IDs are allocated sequentially), the rest queue.
History is kept in <case>/runs/runs.jsonl so it survives restarts."""
import datetime, json, threading, uuid
from pathlib import Path
from runner import config, run as runner

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

class Busy(Exception):
    pass

class JobManager:
    def __init__(self, case_dir, connectors_dir):
        self.case_dir, self.connectors_dir = Path(case_dir), Path(connectors_dir)
        self.log = self.case_dir / "runs" / "runs.jsonl"
        self.jobs = {}
        self.guard = threading.Lock()      # protects self.jobs
        self.one_at_a_time = threading.Lock()

    def start(self, config_name, accept_restricted=False):
        config.load(self.case_dir, config_name)            # raises if the config does not exist
        with self.guard:
            if any(j["config"] == config_name and j["status"] in ("queued", "running") for j in self.jobs.values()):
                raise Busy(f"{config_name} is already queued or running")
            job = {"id": uuid.uuid4().hex[:12], "config": config_name, "status": "queued", "started": now(), "finished": None, "result": None, "error": None}
            self.jobs[job["id"]] = job
        threading.Thread(target=self._work, args=(job, accept_restricted), daemon=True).start()
        return dict(job)

    def start_once(self, connector_id, inputs, accept_restricted=False):
        """A one-off run: the connector and the inputs typed on the page, nothing saved."""
        with self.guard:
            job = {"id": uuid.uuid4().hex[:12], "config": "", "connector": connector_id, "status": "queued", "started": now(), "finished": None, "result": None, "error": None}
            self.jobs[job["id"]] = job
        threading.Thread(target=self._work, args=(job, accept_restricted, inputs), daemon=True).start()
        return dict(job)

    def _work(self, job, accept, once_inputs=None):
        with self.one_at_a_time:
            job["status"] = "running"
            try:
                job["result"] = (runner.run_once(self.case_dir, job["connector"], once_inputs, self.connectors_dir, accept) if once_inputs is not None
                                 else runner.run_config(self.case_dir, job["config"], self.connectors_dir, accept))
                job["status"] = "done"
            except Exception as e:      # report any failure to the page; the server keeps running
                job["error"], job["status"] = f"{type(e).__name__}: {e}", "error"
            job["finished"] = now()
        try:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log, "a") as f:
                f.write(json.dumps(job) + "\n")
        except OSError:
            pass

    def get(self, job_id):
        with self.guard:
            j = self.jobs.get(job_id)
            return dict(j) if j else None

    def recent(self, config_name=None, n=20):
        seen = {}
        if self.log.exists():
            for line in self.log.read_text().splitlines()[-200:]:
                try:
                    j = json.loads(line)
                    seen[j["id"]] = j
                except (ValueError, KeyError):
                    pass
        with self.guard:
            seen.update({k: dict(v) for k, v in self.jobs.items()})
        rows = sorted(seen.values(), key=lambda j: j["started"], reverse=True)
        if config_name:
            rows = [j for j in rows if j["config"] == config_name]
        return rows[:n]
