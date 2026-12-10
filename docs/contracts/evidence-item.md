# Contract: evidence item (v1, frozen from first real-case practice)
One folder per item: `evidence/items/EV-NNNN-slug/` (workspaces that keep them under `investigation/evidence/items/` are also supported; see `datastore/layout.py`). ID `EV-NNNN` is permanent and never reused.

| File | Required | Purpose |
|---|---|---|
| `content.md` | yes | Markdown summary or transcription; first heading is the title |
| `source.json` | yes | `ev_id, slug, type, original_filename, sha256, url or source, collected, source_tier, overall_status` |
| `chain-of-custody.md` | yes | Who collected it, when, how |
| `manifest.csv` | yes | `file,sha256` for every file in the item |
| `originals/` | when a file exists | Untouched originals |
| `text/` | optional | Extracted text (OCR, transcripts), named after the original |

Rules: originals are never edited; `manifest.csv` is rewritten whenever any file changes; every fact in the datastore cites one or more EV IDs.
Known gap in the source case: some manifests went stale after later edits to `content.md`; the new tooling must verify manifests and refuse to ship a mismatch.
