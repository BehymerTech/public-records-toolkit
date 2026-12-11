# Contract: evidence item (v2: the database holds the record)
One folder per item: `evidence/items/EV-NNNN-slug/` (workspaces that keep them under `investigation/evidence/items/` are also supported; see `datastore/layout.py`). ID `EV-NNNN` is permanent and never reused.

**What is on disk.** Only the untouched original files: `originals/`. Nothing is generated beside them.

**What is in the database** (`datastore/case.db`, which is the record to back up):

| Table | Holds |
|---|---|
| `evidence` | the descriptive fields (title, type, tier, source, collected date, status, original SHA-256) and the Markdown summary (`content_md`) |
| `evidence_files` | every original (path, size, SHA-256) and the extracted text (`text_md`, searchable); the summary and text have no file |
| `evidence_events` | the chain of custody: collected (by which connector, with which inputs), text added by OCR, exported |

Rules: originals are never edited; every fact in the datastore cites one or more EV IDs; `tools/evidence_tools.py verify` (and `ingest.verify_item`) re-hashes the originals against the recorded SHA-256 and reports a mismatch, a missing file or an unrecorded file.

**Handing an item over.** `GET /api/evidence/EV-NNNN/bundle` (the "Export custody bundle" link on the item) or `tools/evidence_tools.py export` builds a zip on request: the originals, the text, the summary, and a generated `source.json`, `manifest.csv` and `chain-of-custody.md`. Nothing extra is stored.

**Older items** (made before v2) keep `content.md`, `source.json`, `chain-of-custody.md`, `manifest.csv` and `text/` on disk and are still read and verified through their manifest. `tools/convert_evidence.py` converts them once: it loads their record into the database, archives the old files in one zip and leaves only `originals/`.
