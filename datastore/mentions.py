"""Match the names the case holds against one evidence item's text, on request: for an item whose matching was held (a signed-in capture that may
still hold the account's own chats), once a person has checked its text. The same rules as the dropbox's evidence step (connectors/tools/file-evidence):
exact full names that belong to one record, and no mention where an address or middle name printed with the name shows someone else."""
import importlib.util, json
from pathlib import Path
from . import identity, store

ROOT = Path(__file__).resolve().parents[1]

def _fetch():
    spec = importlib.util.spec_from_file_location("file_evidence_fetch", ROOT / "connectors" / "tools" / "file-evidence" / "fetch.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod

def match(con, ev_id, actor=""):
    """Add `mention` facts for the names in `ev_id`'s text. Returns {added, already, skipped: [(name, reason)], too_many}."""
    from runner.run import entity_index
    fe = _fetch()
    texts = [{"filename": Path(p).name, "text": t} for p, t in con.execute("SELECT path, text_md FROM evidence_files WHERE ev_id=? AND role='text' AND text_md!='' ORDER BY path", (ev_id,))]
    if not texts:
        raise LookupError(f"{ev_id} has no text to match")
    skipped = {}
    hits = fe.find_mentions(texts, entity_index(con), identity.case_area(con), skipped)
    out = {"added": 0, "already": 0, "skipped": [(e["n"], why) for e, why in skipped.values()], "too_many": len(hits) > fe.MAX_MENTIONS}
    if out["too_many"]:
        return out
    for e, fn, snip, cnt in hits.values():
        if con.execute("SELECT 1 FROM facts WHERE entity_id=? AND field='mention' AND source_evidence=?", (e["id"], ev_id)).fetchone():
            out["already"] += 1; continue
        store.add_fact(con, e["id"], "mention", snip, note=f"Named in {ev_id} ({fn}), {cnt} time(s). Matched on the exact full name, which belongs to one record in the case; "
                       f"not yet confirmed to be the same person or organization. Matched on request{' by ' + actor if actor else ''} after the text was checked.",
                       date=store.today(), evidence=ev_id, tier="T3", loaded_from="connector:tool-file-evidence")
        out["added"] += 1
    return out
