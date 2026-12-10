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
| `datastore/` | SQLite schema (`schema.sql`), helpers (`store.py`: IDs, identity matching, facts, board notes), `ingest.py` (case folder to database, manifest verification), and `actions.py` (Markdown tracker import into the actions table, status guessing, manual confirmation) |
| `runner/` | `run.py` (the connector runner: gates restricted connectors, validates output, writes evidence folders, loads facts and board notes; `--config` runs a saved instance), `connector.py` (loads and validates `connector.yaml`), and `config.py` (discovers connectors, validates inputs, saves and loads instance configs) |
| `connectors/` | Jurisdiction connectors, one folder each with a `connector.yaml` and a `fetch` entry point. Shipped: `educator-core` (Ohio licensure profile), `diligent-community` (public meeting schedule and document list: which meetings exist, what is posted, whether minutes are up) and `boarddocs` (meeting list plus detailed agenda text saved as searchable evidence; no vote parsing yet), each with a synthetic offline fixture and each checked once against a live public portal. `_template/` is the starting point |
| `ui/` | The light web UI: `server.py` (stdlib server, host and origin checks), `api/connectors.py` (list connectors, view and save configs), `static/` (shell `index.html`, `app.js` router, `theme.js` picker, `theme-init.js` no-flash loader, `themes.css` palettes, `themes.json`, `style.css` layout, `pages.json`, `pages/connectors.js`) |
| `docs/` | `screenshots/` (UI images for this README) and contracts: `contracts/evidence-item.md` (folder format) and `contracts/connector.md` (connector YAML, draft) |
| `examples/` | `sample-case/`: a fully synthetic case (invented names, `ZZ` IDs, `example.org` URLs) used by the tests |
| `tests/` | `test_datastore.py`: identity matching, idempotence, evidence integrity, plus the two repository guards. `test_actions.py`: tracker import and status confirmation. `test_themes.py`: theme completeness and contrast. `test_ui.py`: API, validation, host/origin checks, static serving. `test_runner.py`: all three connectors end to end, board-note upserts, dropped identifiers, restricted gating, undeclared facts, unsafe filenames, failed connectors |
| `tools/` | `check_case_data.py` (blocks real case data) and `check_readme.py` (keeps this README current) |

## Web UI and connector configs

```mermaid
flowchart LR
  B[Browser<br/>ui/static: index.html, app.js,<br/>pages/connectors.js] -->|GET /api/connectors| S[ui/server.py<br/>127.0.0.1 only]
  B -->|PUT /api/configs/name| S
  S --> A[ui/api/connectors.py]
  A --> D[runner/config.py<br/>discover, validate, save]
  D -->|reads| CY[connectors/**/connector.yaml<br/>declares the inputs]
  D -->|writes| CF[(case/config/connectors/name.yaml)]
  CF -->|python3 -m runner.run --config name| R[runner/run.py]
  R --> W[(case evidence and case.db)]
```

The UI is a tiny stdlib server plus static ES modules: no framework, no build step. A page is one file in `ui/static/pages/` listed in `pages.json`; an API is one module in `ui/api/` with a `register(routes, ctx)` function. The Connectors page lists connectors, builds a form from each connector's declared inputs, and saves the values to `config/connectors/<name>.yaml` in the case workspace (or opens an existing one: `#connectors/<config name>`). Secrets are never stored in configs.

### Themes

Six themes: Light, Dark, Solarized Light, Solarized Dark, Monokai, and Neon Night (an original cyberpunk palette: near-black indigo with cyan and magenta neon and a soft glow). The picker is in the header; the choice is remembered in the browser, and the first visit follows the system light/dark setting. `?theme=<id>` overrides it for one view.

| Light | Neon Night |
|---|---|
| ![Connectors page, light theme](docs/screenshots/connectors-light.png) | ![Connectors page, Neon Night theme](docs/screenshots/connectors-neon-night.png) |

Palettes live in `ui/static/themes.css` (one block per theme, identical tokens) and are listed in `themes.json`. `style.css` uses tokens only, never literal colors. `tests/test_themes.py` fails if a theme is missing a token or any text pair falls below WCAG AA contrast (4.5:1), so a new theme can be tuned by number.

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
python3 -m ui.server --case /tmp/case             # web UI at http://127.0.0.1:8770/ (Connectors page)
python3 -m datastore.actions examples/sample-case/tracker.md --db /tmp/case/datastore/case.db   # import a Markdown tracker
cp -r examples/sample-case /tmp/case && python3 -m datastore.ingest /tmp/case
python3 -m runner.run connectors/oh/educator-core --case /tmp/case \
  --input state_id=ZZ0000011 --input fixture=$PWD/connectors/oh/educator-core/fixtures/profile-ZZ0000011.json
python3 -m datastore.ingest examples/sample-case --db /tmp/sample.db
sqlite3 /tmp/sample.db "select name, count(*) from entities group by name"
```

## Guardrails in code
- `tools/check_case_data.py` runs before every commit and in tests. It blocks state-ID, SSN, phone and non-example email patterns, plus a private blocklist kept outside the repository.
- `datastore/store.py` never merges same-name people without an ID.
- `ui/server.py` binds to 127.0.0.1, refuses requests whose Host header is not the address being served (DNS rebinding), refuses cross-origin writes, requires JSON for writes, caps body size, and serves only files under `ui/static/`. The config API validates names and inputs and never stores secrets.
- `runner/run.py` refuses restricted connectors without `--accept-restricted`, rejects facts a connector did not declare, rejects path-traversal filenames, and writes nothing if a connector fails.
- Connectors drop SSNs and contact details before output. Birth date is kept as a fact for deconfliction of same-name people; it is never a matching key.
- `datastore/ingest.py` verifies evidence manifests (`verify_manifest`) so stale hashes are caught.

## License
MIT. See `LICENSE`.
