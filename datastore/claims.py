"""Findings and claims: import from CSV or an evidence-ledger JSONL file. Standard library only.

import_findings_csv(con, path)   columns (any order, header names case-insensitive): name, state_id, category, status, role,
                                 issue, detail, dps_notified (or notified), evidence. People are matched with the usual
                                 identity rules (official ID first, never a guess).
import_ledger(con, path)         one JSON object per line: claim_id, claim, source, command, result, verified_at. Rows with a
                                 command and result are imported as 'supported' with the command as the basis.
CLI: python3 -m datastore.claims findings|ledger <file> --db <case.db>
"""
import argparse, csv, hashlib, json
from pathlib import Path

from . import store

def import_findings_csv(con, path, loaded_from=None):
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
            con.execute("""INSERT INTO findings(id,entity_id,category,status,role,issue,detail,notified,source_evidence,record_ref,updated,loaded_from)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(loaded_from,record_ref) DO UPDATE SET
                           category=excluded.category,status=CASE WHEN findings.status_manual=1 THEN findings.status ELSE excluded.status END,role=excluded.role,issue=excluded.issue,detail=excluded.detail,
                           notified=excluded.notified,source_evidence=excluded.source_evidence,entity_id=excluded.entity_id,updated=excluded.updated""",
                        (store.new_id(), eid, r.get("category", ""), r.get("status", ""), r.get("role", ""), r.get("issue", ""), r.get("detail", ""),
                         r.get("dps_notified") or r.get("notified", ""), ev, ref, store.today(), loaded_from))
            n += 1
    con.commit()
    return n

def import_ledger(con, path, loaded_from=None):
    loaded_from = loaded_from or Path(path).name
    n = 0
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if not r.get("claim"):
            continue
        supported = bool(r.get("command") and r.get("result"))
        con.execute("""INSERT INTO claims(id,ref,claim,status,confidence,source_evidence,basis,result,created,updated,loaded_from)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(loaded_from,ref) DO UPDATE SET claim=excluded.claim,
                       basis=excluded.basis,result=excluded.result,updated=excluded.updated
                       WHERE claims.id NOT IN (SELECT claim_id FROM claim_history)""",         # one a person has edited is not overwritten
                    (store.new_id(), str(r.get("claim_id") or hashlib.sha1(r["claim"].encode()).hexdigest()[:8]), r["claim"],
                     "supported" if supported else "draft", "unrated", str(r.get("source", "")), str(r.get("command", "")), str(r.get("result", "")),
                     str(r.get("verified_at", ""))[:10] or store.today(), store.today(), loaded_from))
        n += 1
    con.commit()
    return n

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["findings", "ledger"]); ap.add_argument("file"); ap.add_argument("--db", required=True)
    a = ap.parse_args()
    con = store.connect(a.db)
    print((import_findings_csv if a.what == "findings" else import_ledger)(con, a.file))
