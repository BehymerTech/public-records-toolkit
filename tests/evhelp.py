"""Read what a newer evidence item keeps in the database (its summary and extracted text have no file on disk)."""
import sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import ingest

def _con(folder):
    case = ingest.case_of(folder)
    con = sqlite3.connect(case / "datastore" / "case.db"); con.row_factory = sqlite3.Row
    return con

def read(folder, rel):
    """The stored text of <folder>/<rel> (content.md or text/<name>), or None."""
    folder = Path(folder); case = ingest.case_of(folder)
    con = _con(folder)
    try:
        r = con.execute("SELECT text_md FROM evidence_files WHERE ev_id=? AND path=?", (folder.name[:7], (folder / rel).relative_to(case).as_posix())).fetchone()
        return r[0] if r else None
    finally:
        con.close()

def row(folder):
    con = _con(folder)
    try:
        return dict(con.execute("SELECT * FROM evidence WHERE ev_id=?", (Path(folder).name[:7],)).fetchone())
    finally:
        con.close()

def events(folder):
    con = _con(folder)
    try:
        return [dict(r) for r in con.execute("SELECT at, action, detail FROM evidence_events WHERE ev_id=? ORDER BY at, rowid", (Path(folder).name[:7],))]
    finally:
        con.close()
