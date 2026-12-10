#!/usr/bin/env python3
"""Address parcel lookup job. stdin: {"case_dir", "layer_url", "limit"?, "retry_days"?, "fixture"?}; stdout: JSON summary.
Chooses Address entities with no parcel_owner fact (street addresses with a house number; not tried within retry_days) and runs them through the
toolkit's ArcGIS connector in one batch, so the lookup lands as a normal evidence item and its parcel_owner facts are loaded the usual way.
The attempt dates are kept in <case>/config/state/address-parcels.json. Standard library only."""
import datetime as dt, json, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

def main():
    a = json.load(sys.stdin)
    from datastore import addresses
    from runner import run as runner
    case = Path(a["case_dir"])
    limit = max(1, min(int(a.get("limit") or 10), 25))
    days = int(a.get("retry_days") or 90)
    state_f = case / "config" / "state" / "address-parcels.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {}
    today = dt.date.today()
    con = sqlite3.connect(case / "datastore" / "case.db")
    try:
        have = {r[0] for r in con.execute("SELECT entity_id FROM facts WHERE field='parcel_owner'")}
        todo, seen = [], set()
        for eid, name in con.execute("SELECT id, name FROM entities WHERE type='Address' ORDER BY name"):
            n = addresses.normalize(name)
            if eid in have or not n["street"] or n["street"].startswith("PO BOX") or n["street"] in seen:
                continue
            tried = state.get(n["street"])
            if tried and (today - dt.date.fromisoformat(tried)).days < days:
                continue
            seen.add(n["street"]); todo.append((name, n["street"]))
    finally:
        con.close()
    batch = todo[:limit]
    if not batch:
        print(json.dumps({"summary": "no Address entities need a parcel lookup", "looked_up": 0, "waiting": 0})); return
    inputs = {"layer_url": a["layer_url"], "addresses": "\n".join(n for n, _ in batch)}
    if a.get("fixture"):
        inputs["fixture"] = a["fixture"]
    out = runner.run(ROOT / "connectors" / "us" / "arcgis-features", case, inputs)
    state_f.parent.mkdir(parents=True, exist_ok=True)
    state.update({street: today.isoformat() for _, street in batch})
    state_f.write_text(json.dumps(state, indent=1, sort_keys=True))
    print(json.dumps({"summary": f"looked up {len(batch)} address(es); {max(0, len(todo) - len(batch))} still waiting", "looked_up": len(batch), "waiting": len(todo) - len(batch),
                      "evidence": str(out.get("folder", ""))}))

if __name__ == "__main__":
    main()
