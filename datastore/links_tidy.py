"""Remove repeated automatic links, keeping the original of each. Standard library only.

Two links are repeats when they join the same two records with the same label. This module only touches the ones the toolkit derived itself (note `auto:employment`),
never a link a person added or confirmed with their own evidence. In each group the oldest link is kept (the original); every other link is copied whole into
`removed_links` and deleted, and what its basis said is added to the kept link's basis ("also: ...") so nothing it recorded is lost. restore() puts them back."""
import json
from . import store

AUTO = "auto:employment"

def groups(con):
    """[[link ids oldest first]] for each set of repeated automatic links."""
    rows = con.execute("SELECT a_entity_id, b_entity_id, kind, id, created, rowid FROM links WHERE note=? ORDER BY a_entity_id, b_entity_id, kind, COALESCE(created,''), rowid", (AUTO,)).fetchall()
    out, cur, key = [], [], None
    for a, b, k, i, c, _ in rows:
        if (a, b, k) != key:
            if len(cur) > 1:
                out.append(cur)
            cur, key = [], (a, b, k)
        cur.append(i)
    if len(cur) > 1:
        out.append(cur)
    return out

def dedupe(con, reason="repeat of an automatic link"):
    """Set aside every repeat, keep each original. Returns {"groups", "removed", "kept"}. Commits nothing."""
    cols = [r[1] for r in con.execute("PRAGMA table_info(links)")]
    removed = 0
    gs = groups(con)
    for g in gs:
        keep = g[0]
        kb = con.execute("SELECT basis FROM links WHERE id=?", (keep,)).fetchone()[0]
        extra = []
        for rid in g[1:]:
            row = con.execute("SELECT * FROM links WHERE id=?", (rid,)).fetchone()
            d = dict(zip(cols, row))
            con.execute("INSERT OR REPLACE INTO removed_links(id,kept_id,row,reason,removed) VALUES (?,?,?,?,?)", (rid, keep, json.dumps(d), reason, store.today()))
            con.execute("DELETE FROM links WHERE id=?", (rid,))
            if d["basis"] and d["basis"] not in kb and d["basis"] not in extra:
                extra.append(d["basis"])
            removed += 1
        if extra:
            con.execute("UPDATE links SET basis=? WHERE id=?", ((kb + " | also: " + " | also: ".join(extra))[:2000], keep))
    return {"groups": len(gs), "removed": removed, "kept": len(gs)}

def restore(con, link_id=None):
    """Put set-aside links back (one, or all). Returns how many."""
    ids = [link_id] if link_id else [r[0] for r in con.execute("SELECT id FROM removed_links")]
    n = 0
    for i in ids:
        r = con.execute("SELECT row FROM removed_links WHERE id=?", (i,)).fetchone()
        if r is None:
            continue
        d = json.loads(r[0])
        con.execute(f"INSERT OR IGNORE INTO links({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
        con.execute("DELETE FROM removed_links WHERE id=?", (i,)); n += 1
    return n
