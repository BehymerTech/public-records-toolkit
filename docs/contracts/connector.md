# Contract: connector (v0.1)
A connector is a folder `connectors/<jurisdiction>/<name>/` with `connector.yaml` and an entry point. Requires PyYAML in the runner only.

```yaml
id: oh-educator-core
jurisdiction: US-OH
title: Ohio educator licensure profile
tier: T1                    # source tier of what it fetches
sensitivity: normal         # normal | restricted (needs --accept-restricted; shows terms_note)
fetch: python3 fetch.py     # run with the connector folder as cwd
timeout: 300                # optional: seconds the run may take (default 300, at most 7200)
inputs:
  - {name: state_id, type: string, required: true}
emits:
  evidence: {type: document}
  board_notes:             # optional: the note kinds the connector may emit (vote | event | note)
    - {kind: event}
  facts:                    # the ONLY (entity_type, field) pairs the connector may emit
    - {entity_type: Person, field: credential}
polling: {recommended: weekly, minimum: daily}   # optional: how often a saved config may ask this source (daily | weekly | monthly)
rate_limit: 1 req/s
terms_note: "Public record; see the source site's terms."
```

## Runtime
- The runner passes inputs as one JSON object on **stdin** and reads one JSON document from **stdout**. Non-zero exit, invalid JSON or failed validation means nothing is written.
- The connector never receives the case path. The **runner** assigns the next `EV-NNNN`, writes the evidence folder, hashes every file, records the item in the database (summary, text, SHA-256 of every original, chain of custody) and loads facts, so provenance is uniform.

## Output document
```json
{
  "evidence": {
    "title": "...", "type": "document", "tier": "T1", "source_location": "https://...", "collected": "YYYY-MM-DD",
    "content_md": "# markdown summary",
    "originals": [{"filename": "profile.json", "text": "..."}],
    "text": [{"filename": "profile.txt", "text": "..."}]
  },
  "facts": [
    {"entity_type": "Person", "name": "Last, First", "state_id": "optional", "field": "credential",
     "value": "...", "note": "...", "date": "YYYY-MM-DD", "record_ref": "optional grouping key"}
  ]
}
```
Optional `board_notes`: `[{"kind": "event", "meeting_date": "YYYY-MM-DD", "record_ref": "stable key", "title": "", "body_md": "", "meeting_type": "", "item_ref": "", "result": ""}]`. A vote may also carry `mover`, `seconder`, `yes_n`, `no_n`, `abstain_n`, `absent_n` and `ballots` (`{"Member Name": "Yes|No|Abstain|Absent"}` for a recorded roll call); an event may carry `event_kind` (the chart's marker group, such as `board` or `supt`). The document may name the board the notes belong to with a top-level `"board": "Example School Board"` or `{"name": ..., "parent": "Example City Schools"}`; the runner creates that board entity (and ties it to its parent) if it is new, which is how one case holds votes from several boards and several sources. Notes are upserted on `(connector, record_ref)`, so re-running a connector updates a meeting's note in place (for example when minutes get posted) instead of duplicating it.

Each original has exactly one of `text`, `content_b64`, or `copy_from` (the path of a file inside the case's `dropbox/` folder, which the runner copies byte for byte; any other path is refused). Filenames are plain names (no `/`, no `..`). Person facts go through the identity-matching rules; Business and Address facts match on exact name.

## Rules for connector authors
- A fact may carry `url` (the page it came from, when the evidence has several) and `known_only: true` (a long public list: add it only when exactly one person in the case has that name, skip a line the case already holds, and never create anyone).
- Pay lines in personnel lists are read by `datastore/payrows.py`, never by a connector's own pattern.
- Fetch public records only. Drop SSNs and contact details. Keep only the birth year when the source publishes a birth date or year: it is stored as a `birth_year` fact to deconflict same-name people, and is never an automatic matching key. The full date is not imported.
- Space requests (`rate_limit`) and identify the client honestly.
- Mark anything sensitive as `restricted` and explain the legal-use limits in `terms_note`.
- Ship a synthetic offline fixture; tests must not touch the network.

## Transform connectors and pipelines
A connector may set `kind: transform` in `connector.yaml`. It is a pipeline step, not a source: it receives a `file` (inside the dropbox) and a `work_dir`, writes its results under `work_dir`, and prints a short JSON summary. Nothing is recorded as evidence by a transform. A **pipeline** (`<case>/config/pipelines/<name>.yaml`) chains steps for every file dropped in `<case>/dropbox/inbox/`: transforms first, then a normal connector (such as `tool-file-evidence`) that registers the evidence. Placeholders in a step's inputs: `{file}`, `{name}`, `{sha}`, `{work_dir}`, `{ev_id}`. Each step is logged to `runs/pipeline.jsonl`. See `runner/pipeline.py`.

## Job connectors
`kind: job` is a maintenance task on the case itself, such as `tool-backup`. The runner adds `case_dir` to its inputs (so only connectors you trust should be jobs), runs it while holding the write lock, and records its short JSON summary in the run history instead of an evidence item. A saved config may set `at: "02:00"` with `schedule: daily` to run at that local time each day instead of every 24 hours after the last run. A job that reads the investigator's own storage may declare `polling: {recommended: often, minimum: often}`: a config can then run at every scheduler check (`schedule: often`, about every 10 minutes). Such a job returns `quiet: true` when it found nothing to do (the check is kept in `runs/quiet.json`, not added to the run history) and `dropbox_added: N` when it put files in `<case>/dropbox/inbox` (each with a `<name>.source.json` giving `provided`, the chain-of-custody line); the runner then files the inbox at once. See `tools/nextcloud-inbox`.

A connector that logs in to the investigator's own account declares the password as `credentials:` (same fields as `secrets:`: name, label, help_url, required) instead of `secrets:`. A credential belongs to one saved config, not to the case, so several configs of the connector can each use a different account: it is entered on the config's form, stored in `<case>/secrets/configs/<config name>.yaml` (folder 0700, file 0600), handed only to that config's runs as an environment variable, and never listed under Settings, API tokens. A config without a required credential waits instead of failing, and such a connector cannot be run once without a saved config.

## Secrets (API tokens)
A connector that needs a token lists it in its manifest: `secrets: [{name: COURTLISTENER_API_TOKEN, label: ..., help_url: ..., required: true}]`. A person enters it under Settings, API tokens; it is stored in `<case>/secrets/secrets.yaml` (0600), never in a saved config or backup, and the runner passes it to that connector only, as the environment variable of that name (a server environment variable of the same name is the fallback). A run without a required token fails with a clear message, and a scheduled config waits (shown as blocked) instead of failing and backing off. Fixture runs need no token.

## Manual connectors
`kind: manual` is for a source a person has to capture: a login, a CAPTCHA, a fee, a form that bars automated use, or a page that only makes sense when someone looks at it. It has no `fetch` and nothing for the runner to execute. Instead it carries exact steps:

```yaml
id: oh-sos-business-search
kind: manual
jurisdiction: OH
title: Ohio Secretary of State business filings (capture a filing by hand)
tier: T1
sensitivity: normal            # restricted shows a notice first
inputs:
  - {name: business, type: string, required: true}
manual:
  url: https://businesssearch.ohiosos.gov/      # where to go (or url_input: <an input holding the address>)
  why_manual: "A form that needs a person to run it."
  accepts: [pdf, png, jpg]                      # what to upload
  save_as: "oh-sos-{business}-{date}"           # suggested file name; {input} and {date} are filled in
  steps:                                         # at least three; {input} is replaced by what the person typed
    - "Open the business search ..."
```

On the Connectors page the steps are shown with the person's inputs filled in, with the link to the source and an **Upload to the dropbox** button. The upload goes through the normal dropbox pipeline (text, OCR, pay records, evidence) and the evidence item's chain of custody records the connector, the source address and the search the person made. A manual connector can be saved as a named config to remember a search, but it can never be run or scheduled (the runner refuses).
