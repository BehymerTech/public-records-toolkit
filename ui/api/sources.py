"""API: a live summary of what this case rests on (evidence by kind and tier, where facts came from, data tables, recent runs).
Shown at the bottom of the Sources & methods help page so the page never goes out of date."""
import json
from pathlib import Path
from . import _db
from datastore import diskcount

def register(routes, ctx):
    def stats(ctx, m, body, q=None):
        diskcount.start(ctx.case_dir)                   # first view starts the background recount (every 30 minutes)
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False}
        try:
            one = lambda sql: con.execute(sql).fetchone()[0]
            ev_types = [{"type": r[0] or "(none)", "count": r[1]} for r in con.execute("SELECT type, COUNT(*) FROM evidence GROUP BY type ORDER BY 2 DESC")]
            tiers = [{"tier": r[0] or "(unrated)", "count": r[1]} for r in con.execute("SELECT tier, COUNT(*) FROM evidence GROUP BY tier ORDER BY tier")]
            sources = [{"source": r[0] or "(manual)", "facts": r[1], "entities": r[2]} for r in con.execute(
                "SELECT loaded_from, COUNT(*), COUNT(DISTINCT entity_id) FROM facts GROUP BY loaded_from ORDER BY 2 DESC LIMIT 40")]
            tables = [{"name": r[0], "title": r[1], "rows": r[2], "source": r[3]} for r in con.execute("SELECT name, title, rows, source_path FROM data_tables ORDER BY name")]
            runs = []
            p = Path(ctx.case_dir) / "runs" / "runs.jsonl"
            if p.exists():
                for line in p.read_text().splitlines()[-10:]:
                    try:
                        j = json.loads(line); runs.append({"config": j.get("config"), "status": j.get("status"), "finished": j.get("finished")})
                    except ValueError:
                        pass
            return 200, {"datastore": True, "evidence": one("SELECT COUNT(*) FROM evidence"), "files": one("SELECT COUNT(*) FROM evidence_files"),
                         "bytes": one("SELECT COALESCE(SUM(size_bytes),0) FROM evidence_files"), "entities": one("SELECT COUNT(*) FROM entities"), "facts": one("SELECT COUNT(*) FROM facts"),
                         "disk": diskcount.last(ctx.case_dir), "evidence_types": ev_types, "tiers": tiers, "fact_sources": sources, "tables": tables, "recent_runs": runs[::-1]}
        finally:
            con.close()

    routes.add("GET", r"/api/sources/stats", stats)
