# Public Records Toolkit

A full suite of tools to gather, process, and create signals from public records. Local-first toolkit for investigating public institutions. Scope, non-goals and guardrails: [CHARTER.md](CHARTER.md). Status: pre-alpha.

> Keep this file current. See [CONTRIBUTING.md](CONTRIBUTING.md): `tools/check_readme.py` fails the commit if a directory, module or connector is missing here.

## Data flow

```mermaid
flowchart LR
  subgraph Sources["Public sources"]
    S1[Agency sites and portals]
    S2[Court and licensing records]
    S3[Meeting packets, minutes, video]
    S4[Records-request replies]
  end
  subgraph Connectors["connectors/"]
    C1[Connector subprocess:<br/>JSON in, JSON out]
  end
  RUN["runner/run.py<br/>validates output, assigns EV ID,<br/>hashes and writes evidence,<br/>adds facts and board notes with provenance"]
  subgraph Case["Private case workspace (never in this repo)"]
    EV[(evidence/items<br/>EV-NNNN folders)]
    DB[(case.db<br/>SQLite)]
  end
  subgraph Tables["datastore/"]
    T1[entities and facts]
    T2[actions]
    T3[board_notes]
    T4[evidence and evidence_files]
  end
  OUT[Explorer, reports,<br/>claims ledger]
  S1 & S2 & S3 --> C1 --> RUN
  S4 -->|manual capture| EV
  RUN --> EV
  RUN --> DB
  EV -->|datastore/ingest.py| DB
  DB --- T1 & T2 & T3 & T4
  DB --> OUT
  T1 -.cites EV IDs.-> T4
  T2 -.cites EV IDs.-> T4
  T3 -.cites EV IDs.-> T4
```

## Data model

```mermaid
erDiagram
  ENTITIES ||--o{ FACTS : "has"
  ENTITIES ||--o{ FACTS : "related_entity_id"
  ENTITIES ||--o{ ACTIONS : "to / subject"
  ENTITIES ||--o{ BOARD_NOTES : "about"
  EVIDENCE ||--o{ EVIDENCE_FILES : "contains"
  EVIDENCE }o--o{ FACTS : "cited by EV ID"
  EVIDENCE }o--o{ ACTIONS : "cited by EV ID"
  EVIDENCE }o--o{ BOARD_NOTES : "cited by EV ID"
  ENTITIES { text id PK "uuid4" 
             text type "Person, Address, Business"
             text name
             text updated }
  FACTS { text id PK
          text field
          text value
          text source_evidence
          text match_basis }
  ACTIONS { text ref
            text kind
            text status "new, pending, complete"
            text status_basis "heuristic or manual" }
  BOARD_NOTES { text kind "vote, event, note"
                text meeting_date
                text result }
  EVIDENCE { text ev_id PK "EV-NNNN"
             text tier
             text source_location
             text content_md }
  EVIDENCE_FILES { text path
                   text role "original, text, content, metadata"
                   text sha256 }
```

## Identity matching (why people are never guessed)

```mermaid
flowchart TD
  IN[Record with a name, maybe a state ID] --> Q1{State ID given?}
  Q1 -->|yes, known| A[Attach to that person]
  Q1 -->|yes, new| Q2{Exactly one same-name person<br/>with no ID yet?}
  Q2 -->|yes| B[Adopt the ID onto that person]
  Q2 -->|no| N[Create a new person]
  Q1 -->|no| Q3{Exactly one same-name person?}
  Q3 -->|yes| C[Attach by exact name]
  Q3 -->|none| D[Create name-only person]
  Q3 -->|several| E[Ambiguity bucket for human review]
```

## Repository map

| Path | What it is |
|---|---|
| `datastore/` | SQLite schema (`schema.sql`), helpers (`store.py`: IDs, identity matching, facts), and `ingest.py` (case folder to database, manifest verification) |
| `runner/` | `run.py` (the connector runner: gates restricted connectors, validates output, writes evidence folders, loads facts) and `connector.py` (loads and validates `connector.yaml`) |
| `connectors/` | Jurisdiction connectors, one folder each with a `connector.yaml` and a `fetch` entry point. Shipped: `educator-core` (Ohio licensure profile) and `diligent-community` (public meeting schedule and document list: which meetings exist, what is posted, whether minutes are up), each with a synthetic offline fixture. `_template/` is the starting point |
| `docs/` | Contracts: `contracts/evidence-item.md` (folder format) and `contracts/connector.md` (connector YAML, draft) |
| `examples/` | `sample-case/`: a fully synthetic case (invented names, `ZZ` IDs, `example.org` URLs) used by the tests |
| `tests/` | `test_datastore.py`: identity matching, idempotence, evidence integrity, plus the two repository guards. `test_runner.py`: both connectors end to end, board-note upserts, dropped identifiers, restricted gating, undeclared facts, unsafe filenames, failed connectors |
| `tools/` | `check_case_data.py` (blocks real case data) and `check_readme.py` (keeps this README current) |

## How a connector run works

```mermaid
sequenceDiagram
  participant U as Investigator
  participant R as runner/run.py
  participant C as Connector (subprocess)
  participant W as Case workspace
  U->>R: connector, case folder, inputs
  R->>R: load connector.yaml, check sensitivity
  alt restricted and not opted in
    R-->>U: refuse with legal-use notice
  end
  R->>C: inputs as JSON on stdin
  C->>C: fetch public record, drop SSN and contact details
  C-->>R: evidence and facts as JSON on stdout
  R->>R: validate: declared facts only, safe filenames
  R->>W: write EV folder (originals, content.md, source.json, manifest.csv)
  R->>W: add entities, facts and board notes, citing the new EV ID
  R-->>U: EV ID and fact count
```

## Try it

```bash
pip install -r requirements.txt                   # PyYAML, needed for connectors
python3 -m unittest discover -s tests -v          # run everything
cp -r examples/sample-case /tmp/case && python3 -m datastore.ingest /tmp/case
python3 -m runner.run connectors/oh/educator-core --case /tmp/case \
  --input state_id=ZZ0000011 --input fixture=$PWD/connectors/oh/educator-core/fixtures/profile-ZZ0000011.json
python3 -m datastore.ingest examples/sample-case --db /tmp/sample.db
sqlite3 /tmp/sample.db "select name, count(*) from entities group by name"
```

## Guardrails in code
- `tools/check_case_data.py` runs before every commit and in tests. It blocks state-ID, SSN, phone and non-example email patterns, plus a private blocklist kept outside the repository.
- `datastore/store.py` never merges same-name people without an ID.
- `runner/run.py` refuses restricted connectors without `--accept-restricted`, rejects facts a connector did not declare, rejects path-traversal filenames, and writes nothing if a connector fails.
- Connectors drop SSNs and contact details before output. Birth date is kept as a fact for deconfliction of same-name people; it is never a matching key.
- `datastore/ingest.py` verifies evidence manifests (`verify_manifest`) so stale hashes are caught.

## License
MIT. See `LICENSE`.
