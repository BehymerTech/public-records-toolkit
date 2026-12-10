"""API for the Dashboard page: counts across the datastore, evidence by tier, recent runs, and the list of views."""
from . import _db

from .evidence import tier_of
from .actions import COLS, FROM, _decorate

def register(routes, ctx):
    def dashboard(ctx, m, body, q=None):
        con = _db.ro(ctx)
        if con is None:
            return 200, {"datastore": False}
        try:
            one = lambda sql: con.execute(sql).fetchone()[0]
            pairs = lambda sql: {k: v for k, v in con.execute(sql).fetchall()}
            out = {
                "datastore": True,
                "entities": pairs("SELECT type, COUNT(*) FROM entities GROUP BY type"),
                "persons_with_state_id": one("SELECT COUNT(DISTINCT entity_id) FROM facts WHERE field='state_id'"),
                "ambiguous_buckets": one("SELECT COUNT(*) FROM facts WHERE field='bucket'"),
                "facts": one("SELECT COUNT(*) FROM facts"),
                "actions": pairs("SELECT status, COUNT(*) FROM actions GROUP BY status"),
                "actions_attention": sum(1 for r in _decorate(con, [dict(x) for x in con.execute(f"SELECT {COLS} {FROM}")]) if r["attention"]),
                "actions_unconfirmed": one("SELECT COUNT(*) FROM actions WHERE status_basis='heuristic'"),
                "board_notes": pairs("SELECT kind, COUNT(*) FROM board_notes GROUP BY kind"),
                "latest_meeting": one("SELECT COALESCE(MAX(meeting_date),'') FROM board_notes"),
                "evidence": one("SELECT COUNT(*) FROM evidence"),
                "evidence_by_tier": pairs(f"SELECT {tier_of("tier")} t, COUNT(*) FROM evidence GROUP BY t ORDER BY t"),
                "evidence_files": one("SELECT COUNT(*) FROM evidence_files"),
                "last_change": max(one("SELECT COALESCE(MAX(updated),'') FROM entities"), one("SELECT COALESCE(MAX(updated),'') FROM actions"),
                                   one("SELECT COALESCE(MAX(updated),'') FROM board_notes")),
            }
            return 200, out
        finally:
            con.close()
    routes.add("GET", r"/api/dashboard", dashboard)
