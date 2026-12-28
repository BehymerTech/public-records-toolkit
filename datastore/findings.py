"""Findings: one list of what is known, or said, about the people and organizations in the case. Standard library only.

A finding is a statement about a record, with how sure it is and what it rests on. A tip nobody has checked and a fact shown by a document are both findings; their
status tells them apart (claims were a separate list until Dec. 2026: store.connect moves them here, keeping their C- numbers, comments and history):
  tip         heard, not shown by evidence        disputed   the evidence disagrees
  open        shown by evidence, needs work       retracted  wrong, kept for the record
  supported   checked: has a basis and evidence   closed     dealt with, or background
                                                  cleared    checked, no problem found
A status word from a source file or an older case is turned into one of these by canon(); the word as written is kept in status_note. A status set here is marked
manual, so reloading the source file does not put the old value back. Every change is written to finding_edits.

import_csv(con, path)     columns (any order, header names case-insensitive): name, state_id, category, status, role, issue, detail, dps_notified (or notified), evidence.
                          People are matched with the usual identity rules (official ID first, never a guess).
import_ledger(con, path)  one JSON object per line: claim_id, claim, source, command, result, verified_at. Rows with a command and a result come in as supported, the others as tips.
CLI: python3 -m datastore.findings csv|ledger <file> --db <case.db>
"""
import argparse, csv, datetime, hashlib, json, re
from pathlib import Path
from . import store

NEEDS_WORK = ("tip", "open", "disputed")                       # what the Findings page opens on; the rest are settled and stay on the record they are about
STATUSES = ("tip", "open", "supported", "disputed", "retracted", "closed", "cleared")
CONFIDENCE = ("unrated", "low", "medium", "high")
MEANS = {"draft": "tip", "rumor": "tip", "rumored": "tip", "unverified": "tip", "allegation": "tip", "ok": "cleared", "resolved": "closed", "historical": "closed", "recorded": "closed", "done": "closed", "complete": "closed",
         "confirmed": "supported", "refuted": "disputed"}
COLS = ("issue", "detail", "category", "status", "confidence", "role", "basis", "result", "needs", "source_evidence", "entity_id")
MOST = {"issue": 10000, "detail": 10000, "category": 60, "role": 200, "basis": 4000, "result": 4000, "needs": 1000, "source_evidence": 400}
EVS = re.compile(r"EV-\d{4}(;\s*EV-\d{4})*")
MAX_BATCH, MAX_RESTS = 500, 200

def canon(word, category=""):
    """(status, note): the status a word stands for, and the word itself when it is not one of STATUSES."""
    w = (word or "").strip()
    k = w.lower()
    s = "cleared" if (category or "").lower() in ("cleared", "not-needed") else k if k in STATUSES else MEANS.get(k, "open")
    return s, ("" if k == s else w)

def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

def log(con, fid, changes, actor=""):
    con.execute("INSERT INTO finding_edits(finding_id,changed_at,actor,changes) VALUES (?,?,?,?)", (fid, _now(), actor, json.dumps(changes, ensure_ascii=False)))

def _may_support(basis, evidence):
    return bool((basis or "").strip() and (evidence or "").strip())

NEEDS = "A finding can be marked supported only with a basis (how it is known) and the evidence it rests on. Use Edit to add them."

def set_status(con, ids, status, actor=""):
    """Set `status` on each finding. Returns {"changed", "unchanged", "missing": [ids], "refused": [ids]}: refused are those without the basis and evidence that
    supported needs. The caller commits."""
    status = (status or "").strip()
    if status not in STATUSES:
        raise ValueError("status must be one of: " + ", ".join(STATUSES))
    ids = list(dict.fromkeys(str(i) for i in ids))
    if not ids:
        raise ValueError("choose at least one finding")
    if len(ids) > MAX_BATCH:
        raise ValueError(f"at most {MAX_BATCH} findings at a time")
    out = {"changed": 0, "unchanged": 0, "missing": [], "refused": []}
    for fid in ids:
        row = con.execute("SELECT status, basis, source_evidence FROM findings WHERE id=?", (fid,)).fetchone()
        if row is None:
            out["missing"].append(fid)
        elif row[0] == status:
            con.execute("UPDATE findings SET status_manual=1 WHERE id=?", (fid,)); out["unchanged"] += 1
        elif status == "supported" and not _may_support(row[1], row[2]):
            out["refused"].append(fid)
        else:
            con.execute("UPDATE findings SET status=?, status_note='', status_manual=1, updated=? WHERE id=?", (status, store.today(), fid))
            log(con, fid, {"status": [row[0], status]}, actor); out["changed"] += 1
    return out

def _name(con, eid):
    r = con.execute("SELECT name FROM entities WHERE id=?", (eid,)).fetchone() if eid else None
    return r[0] if r else ""

def _check(con, new, old):
    if not new["issue"]:
        raise ValueError("say what was found")
    for k, most in MOST.items():
        if new[k] != old.get(k) and len(new[k]) > most:
            raise ValueError(f"{'the finding' if k == 'issue' else k.replace('source_', '')} is too long (at most {most:,} characters)")
    if new["status"] not in STATUSES or new["confidence"] not in CONFIDENCE:
        raise ValueError("unknown status or confidence")
    # an imported finding may name its source in words; what is written here must be evidence ids
    if new["source_evidence"] != old.get("source_evidence") and new["source_evidence"] and not EVS.fullmatch(new["source_evidence"]):
        raise ValueError("evidence must be EV ids like EV-0001; EV-0002")
    if new["entity_id"] and new["entity_id"] != old.get("entity_id") and not _name(con, new["entity_id"]):
        raise ValueError("no such entity")
    if new["status"] == "supported" and not _may_support(new["basis"], new["source_evidence"]) and any(new[k] != old.get(k) for k in ("status", "basis", "source_evidence")):
        raise ValueError(NEEDS)                                    # one that came in without them can still have its other fields changed

def set_rests_on(con, fid, others):
    """Replace the findings this one rests on. An unknown id is an error, never silently dropped."""
    ids = list(dict.fromkeys(str(i) for i in (others or [])))
    if len(ids) > MAX_RESTS:
        raise ValueError("too many findings")
    for i in ids:
        if i == fid:
            raise ValueError("a finding cannot rest on itself")
        if con.execute("SELECT 1 FROM findings WHERE id=?", (i,)).fetchone() is None:
            raise ValueError("no such finding: " + i)
        if con.execute("SELECT 1 FROM finding_support WHERE finding_id=? AND rests_on=?", (i, fid)).fetchone():
            raise ValueError("two findings cannot rest on each other")
    con.execute("DELETE FROM finding_support WHERE finding_id=?", (fid,))
    con.executemany("INSERT INTO finding_support(finding_id, rests_on, created) VALUES (?,?,?)", [(fid, i, store.today()) for i in ids])

def _clean(b, base):
    new = {**base, **{k: str(b[k] if b[k] is not None else "").strip() for k in COLS if k in b}}
    new["entity_id"] = new["entity_id"] or None
    return new

def add(con, b, actor=""):
    """A finding written by hand. Returns {"id", "ref"}. The caller commits (or rolls back on ValueError)."""
    new = _clean(b, {**dict.fromkeys(COLS, ""), "status": "tip", "confidence": "unrated", "entity_id": None})
    _check(con, new, {})
    fid = store.new_id()
    con.execute(f"INSERT INTO findings(id,{','.join(COLS)},status_manual,record_ref,created,updated,loaded_from) VALUES (?,{','.join('?' * len(COLS))},1,?,?,?,'ui')",
                (fid, *(new[c] for c in COLS), fid, store.today(), store.today()))
    set_rests_on(con, fid, b.get("rests_on"))
    return {"id": fid, "ref": con.execute("SELECT ref FROM findings WHERE id=?", (fid,)).fetchone()[0]}

def edit(con, fid, b, actor=""):
    """Change any part of a finding; only the fields given are touched, and what they said is kept in its history."""
    row = con.execute(f"SELECT {','.join(COLS)} FROM findings WHERE id=?", (fid,)).fetchone()
    if row is None:
        raise LookupError("no such finding")
    old = dict(zip(COLS, row)); new = _clean(b, old)
    _check(con, new, old)
    changes = {k: [old[k], new[k]] for k in COLS if (old[k] or "") != (new[k] or "")}
    if "entity_id" in changes:
        changes["about"] = [_name(con, x) for x in changes.pop("entity_id")]
    if "rests_on" in b:
        was = {r[0] for r in con.execute("SELECT rests_on FROM finding_support WHERE finding_id=?", (fid,))}
        now = {str(i) for i in b["rests_on"] or []}
        if was != now:
            set_rests_on(con, fid, b["rests_on"])
            changes["rests on"] = [f"{len(was)} linked", f"{len(now)} linked"]
    if changes:
        con.execute(f"UPDATE findings SET {','.join(c + '=?' for c in COLS)}, status_note=CASE WHEN ? THEN '' ELSE status_note END, status_manual=CASE WHEN ? THEN 1 ELSE status_manual END, edited=CASE WHEN ? THEN 1 ELSE edited END, updated=? WHERE id=?",
                    (*(new[c] for c in COLS), "status" in changes, "status" in changes, bool(set(changes) - {"status"}), store.today(), fid))
        log(con, fid, changes, actor)
    return {"id": fid, "status": new["status"], "changed": sorted(changes), "about": _name(con, new["entity_id"])}

def history(con, fid):
    return [{"at": r[0], "actor": r[1], "changes": json.loads(r[2])} for r in con.execute("SELECT changed_at, actor, changes FROM finding_edits WHERE finding_id=? ORDER BY changed_at DESC, id DESC", (fid,))]

# ---- files

def import_csv(con, path, loaded_from=None):
    loaded_from = loaded_from or Path(path).name
    n = 0
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            name = r.get("name", "")
            if not name and not r.get("issue"):
                continue
            ev = r.get("evidence", "")
            eid = store.person(con, name, r.get("state_id", ""), ev, "", loaded_from)[0] if name else None
            ref = hashlib.sha1(f"{name}|{r.get('state_id','')}|{r.get('issue','')}".encode()).hexdigest()[:12]
            status, note = canon(r.get("status", ""), r.get("category", ""))
            con.execute("""INSERT INTO findings(id,entity_id,category,status,status_note,role,issue,detail,notified,source_evidence,record_ref,created,updated,loaded_from)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(loaded_from,record_ref) DO UPDATE SET
                           category=excluded.category,status=CASE WHEN findings.status_manual=1 THEN findings.status ELSE excluded.status END,
                           status_note=CASE WHEN findings.status_manual=1 THEN findings.status_note ELSE excluded.status_note END,role=excluded.role,issue=excluded.issue,detail=excluded.detail,
                           notified=excluded.notified,source_evidence=excluded.source_evidence,entity_id=excluded.entity_id,updated=excluded.updated
                           WHERE findings.edited=0""",                    # one a person has edited is not overwritten
                        (store.new_id(), eid, r.get("category", ""), status, note, r.get("role", ""), r.get("issue", ""), r.get("detail", ""),
                         r.get("dps_notified") or r.get("notified", ""), ev, ref, store.today(), store.today(), loaded_from))
            n += 1
    con.commit()
    return n

def import_ledger(con, path, loaded_from=None):
    loaded_from = loaded_from or Path(path).name
    n = 0
    for line in Path(path).read_text().splitlines():
        r = json.loads(line) if line.strip() else {}
        if not r.get("claim"):
            continue
        ref = str(r.get("claim_id") or hashlib.sha1(r["claim"].encode()).hexdigest()[:8])
        con.execute("""INSERT INTO findings(id,ref,issue,status,confidence,source_evidence,basis,result,record_ref,created,updated,loaded_from)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(loaded_from,record_ref) DO UPDATE SET issue=excluded.issue,
                       basis=excluded.basis,result=excluded.result,updated=excluded.updated WHERE findings.edited=0""",
                    (store.new_id(), ref, r["claim"], "supported" if r.get("command") and r.get("result") else "tip", "unrated", str(r.get("source", "")), str(r.get("command", "")),
                     str(r.get("result", "")), ref, str(r.get("verified_at", ""))[:10] or store.today(), store.today(), loaded_from))
        n += 1
    con.commit()
    return n

# ---- cases made before claims became findings

def migrate(con):
    """See _migrate. All or nothing: a failure leaves the case as it was."""
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "findings" not in have:
        return
    if "needs" not in {r[1] for r in con.execute("PRAGMA table_info(findings)")}:
        con.execute("ALTER TABLE findings ADD COLUMN needs TEXT NOT NULL DEFAULT ''")
    if "claims" in have or "finding_history" in have or "ref" not in {r[1] for r in con.execute("PRAGMA table_info(findings)")}:
        if con.in_transaction:
            con.commit()
        con.execute("BEGIN IMMEDIATE")
        try:
            _migrate(con); con.commit()
        except Exception:
            con.rollback(); raise
    con.execute("""CREATE TRIGGER IF NOT EXISTS findings_ref AFTER INSERT ON findings WHEN NEW.ref='' BEGIN
                   UPDATE findings SET ref=(SELECT printf('F-%04d', 1+COALESCE(MAX(CAST(substr(ref,3) AS INTEGER)),0)) FROM findings WHERE ref GLOB 'F-[0-9]*') WHERE id=NEW.id; END""")

def _migrate(con):
    """Move an older case's claims into findings and its status words into STATUSES. Runs once: while a claims table exists, or findings has no ref yet."""
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    cols = {r[1] for r in con.execute("PRAGMA table_info(findings)")}
    fresh = "ref" not in cols
    for c, ddl in (("ref", "TEXT NOT NULL DEFAULT ''"), ("confidence", "TEXT NOT NULL DEFAULT 'unrated'"), ("basis", "TEXT NOT NULL DEFAULT ''"), ("result", "TEXT NOT NULL DEFAULT ''"),
                   ("status_note", "TEXT NOT NULL DEFAULT ''"), ("status_manual", "INTEGER NOT NULL DEFAULT 0"), ("edited", "INTEGER NOT NULL DEFAULT 0"), ("created", "TEXT")):
        if c not in cols:
            con.execute(f"ALTER TABLE findings ADD COLUMN {c} {ddl}")
    if fresh:
        for fid, st, cat in con.execute("SELECT id, status, category FROM findings").fetchall():
            s, note = canon(st, cat)
            if s != st:
                con.execute("UPDATE findings SET status=?, status_note=? WHERE id=?", (s, note, fid))
        con.execute("UPDATE findings SET ref='F-'||printf('%04d', (SELECT COUNT(*) FROM findings g WHERE g.rowid<=findings.rowid)) WHERE ref=''")
    if "finding_history" in have:
        for fid, at, a, b in con.execute("SELECT finding_id, changed_at, old_status, new_status FROM finding_history ORDER BY changed_at, rowid").fetchall():
            con.execute("INSERT INTO finding_edits(finding_id,changed_at,actor,changes) VALUES (?,?,'',?)", (fid, at.replace("T", " ")[:16], json.dumps({"status": [a, b]})))
        con.execute("DROP TABLE finding_history")
    if "claims" in have:
        n = con.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
        before = con.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
        edited = {r[0] for r in con.execute("SELECT DISTINCT claim_id FROM claim_history")} if "claim_history" in have else set()
        for r in con.execute("SELECT id,ref,claim,status,confidence,tier,subject_entity_id,source_evidence,basis,result,created,updated,loaded_from FROM claims").fetchall():
            con.execute("""INSERT INTO findings(id,ref,issue,status,confidence,tier,entity_id,source_evidence,basis,result,created,updated,loaded_from,record_ref,status_manual,edited)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (r[0], r[1], r[2], canon(r[3])[0], *r[4:], r[1], 1, int(r[0] in edited)))
        if "claim_findings" in have:
            con.execute("INSERT INTO finding_support(finding_id,rests_on,created) SELECT claim_id, finding_id, created FROM claim_findings")
        if "claim_history" in have:
            for cid, at, who, ch in con.execute("SELECT claim_id, changed_at, actor, changes FROM claim_history ORDER BY id").fetchall():
                ch = {{"claim": "issue", "findings": "rests on"}.get(k, k): v for k, v in json.loads(ch).items()}
                con.execute("INSERT INTO finding_edits(finding_id,changed_at,actor,changes) VALUES (?,?,?,?)", (cid, at, who, json.dumps(ch, ensure_ascii=False)))
        con.execute("UPDATE comments SET target_type='finding' WHERE target_type='claim'")
        if con.execute("SELECT COUNT(*) FROM findings").fetchone()[0] != before + n:
            raise RuntimeError("not every claim could be moved into findings: nothing was changed")
        for t in ("claim_findings", "claim_history", "claims"):
            if t in have:
                con.execute(f"DROP TABLE {t}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["csv", "ledger"]); ap.add_argument("file"); ap.add_argument("--db", required=True)
    a = ap.parse_args()
    print((import_csv if a.what == "csv" else import_ledger)(store.connect(a.db), a.file))
