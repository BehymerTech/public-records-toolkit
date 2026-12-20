#!/usr/bin/env python3
"""Read evidence originals that were saved without text. stdin: {"case_dir", "limit"?, "redo"?, "dpi"?}; stdout: a JSON summary.
Every original on disk that has no text of its own is read by datastore/textfill.py: PDFs and images through tool-pdf-ocr (text layer, then OCR),
documents, spreadsheets, email, web pages, CSV, JSON and plain text as text, a .wacz web capture's recorded page text, and a zip's list of contents and
its documents' text. Recordings are left to tool-transcribe-existing. Files tried without result are listed in <case>/config/state/text-existing.json
so they are not retried every run (give their evidence IDs in `redo` to try again). The search index is rebuilt once at the end."""
import datetime as dt, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

def main():
    a = json.load(sys.stdin)
    from datastore import store, textfill
    case = Path(a["case_dir"])
    limit = max(1, min(int(a.get("limit") or 50), 2000))
    redo = {x.strip().upper() for x in str(a.get("redo") or "").split(",") if x.strip()}
    state_f = case / "config" / "state" / "text-existing.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {}
    con = store.connect(case / "datastore" / "case.db")
    try:
        r = textfill.run(con, case, limit=limit, redo=redo, state=state, dpi=int(a.get("dpi") or 200))
        if r["read"]:
            store.rebuild_search(con); con.commit()
    finally:
        con.close()
        state_f.parent.mkdir(parents=True, exist_ok=True)
        state_f.write_text(json.dumps(state, indent=1, sort_keys=True))
    print(json.dumps({"summary": f"read {len(r['read'])} file(s); {len(r['no_text'])} had no readable text; {len(r['failed'])} failed; {r['waiting']} still waiting",
                      **r}))

if __name__ == "__main__":
    main()
