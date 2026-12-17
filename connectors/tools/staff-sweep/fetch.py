#!/usr/bin/env python3
"""Staff sweep job. stdin: {"case_dir", "sweep", "identify"?, "look_up"?, "fixture"?}; stdout: JSON summary.
1. identifies the sweep's pending people (datastore/sweeps.resolve) with the Ohio educator name search;
2. runs the Ohio educator connector for everyone identified, in batches of 150, passing what the case already holds so only new records are filed;
3. re-reads every identified person's flags (datastore/sweeps.assess); a changed flag opens a sub-task of the sweep's Triage task.
Standard library only."""
import importlib.util, json, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
EDU = ROOT / "connectors" / "oh" / "educator-core"
BATCH = 150

def educator():
    spec = importlib.util.spec_from_file_location("educator_core_fetch", EDU / "fetch.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

def person_row(p):
    return {"state_id": p.get("StateID", ""), "last": p.get("LastName", ""), "first": p.get("FirstName", ""), "birth_year": str(p.get("BirthYear") or "")}

def sources(fixture):
    edu = educator()
    if fixture:
        fx = Path(fixture)
        listed = json.load(open(fx / "search.json")).get("PerList", []) if (fx / "search.json").exists() else []
        def search(last, first):
            return [person_row(p) for p in listed if p.get("LastName", "").lower() == last.lower() and (not first or p.get("FirstName", "").lower() == first.lower())]
        def owner(sid):
            f = fx / f"profile-{sid}.json"
            return {"last": json.load(open(f))["person"]["LastName"], "first": json.load(open(f))["person"]["FirstName"]} if f.exists() else None
        return search, owner
    def search(last, first):
        return [person_row(p) for p in edu.clean(edu.get("API/persons/search", **{k: v for k, v in dict(lastName=last, firstName=first).items() if v}).get("PerList") or [])]
    def owner(sid):
        rows = edu.clean(edu.get("api/persons/search", stateID=sid).get("PerList") or [])
        return {"last": rows[0].get("LastName", ""), "first": rows[0].get("FirstName", "")} if rows else None
    return search, owner

def main():
    a = json.load(sys.stdin)
    from datastore import store, sweeps
    from runner import run as runner
    case = Path(a["case_dir"])
    db = case / "datastore" / "case.db"
    n_id = max(1, min(int(a.get("identify") or 150), 400))
    search, owner = sources(a.get("fixture"))
    con = store.connect(db)
    try:
        s = sweeps.get(con, str(a.get("sweep") or ""))
        if s is None:
            raise SystemExit(f"no sweep named {a.get('sweep')!r}: create it on Workflows > Sweeps")
        ident = sweeps.resolve(con, s["id"], search, owner, limit=n_id, actor="staff-sweep")
        con.commit()
        todo = sweeps.to_look_up(con, s["id"]) if (a.get("look_up") or "all") != "none" else []
    finally:
        con.close()
    filed, notes = [], []
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        inputs = {"state_ids": " ".join(sid for sid, _ in part), "known": {sid: k for sid, k in part}}
        if a.get("fixture"):
            inputs["fixture"] = a["fixture"]
        try:
            out = runner.run(EDU, case, inputs)
        except Exception as e:                       # one failed batch does not stop the others; the next run tries again
            notes.append(f"batch {i // BATCH + 1}: {e}"); continue
        if out.get("ev_id") or out.get("folder"):
            filed.append(str(out.get("ev_id") or Path(str(out.get("folder"))).name))
    con = store.connect(db)
    try:
        res = sweeps.assess(con, s["id"], actor="staff-sweep")
        c = sweeps.counts(con, s["id"])
        con.commit()
    finally:
        con.close()
    summary = (f"identified {ident['matched']}, {ident['ambiguous']} ambiguous, {ident['no_record']} with no record" + (f", {ident['left']} still to identify" if ident["left"] else "")
               + f"; looked up {len(todo)}" + (f" (filed {', '.join(filed)})" if filed else " (nothing new)") + f"; {res['assessed']} assessed"
               + (f"; {len(res['changed'])} changed, see {res['task']}" if res["changed"] else ""))
    print(json.dumps({"summary": summary, "identify": ident, "looked_up": len(todo), "filed": filed, "assessed": res["assessed"], "changed": res["changed"],
                      "task": res["task"], "counts": c, "notes": notes + ident["errors"][:20]}))

if __name__ == "__main__":
    main()
