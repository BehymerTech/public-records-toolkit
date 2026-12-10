# Contract: connector (draft v0)
A connector is a folder `connectors/<jurisdiction>/<name>/` with `connector.yaml` and one entry point.

```yaml
id: oh-educator-core
jurisdiction: US-OH
title: Ohio educator licensure lookup
tier: T1                    # source tier of what it fetches
sensitivity: normal         # normal | restricted (opt-in, legal notice shown)
inputs:                     # what the caller supplies
  - {name: name_or_id, type: string}
fetch: python fetch.py      # prints one JSON document to stdout
emits:
  evidence:                 # becomes an EV item (originals + text + source.json)
    type: document
  facts:                    # rows for the datastore
    - {entity_type: Person, field: license_status}
    - {entity_type: Person, field: state_id, identifies: true}
rate_limit: 1 req/s
terms_note: "Public record; see state site terms."
```
The runner, not the connector, writes evidence folders and datastore rows, so provenance and hashing are uniform. Connectors never write outside their output directory.
