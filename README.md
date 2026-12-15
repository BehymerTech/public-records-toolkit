# Public Records Toolkit

A full suite of tools to gather, process, and create signals from public records. Local-first toolkit for investigating public institutions. Scope, non-goals and guardrails: [CHARTER.md](CHARTER.md). Status: pre-alpha.

New here? Read [How records are gathered, weighed and matched](docs/help/sources-and-methods.md) (also under Help in the app, with live counts for your case), then [Start a case](docs/help/workflow-first-case.md).

> Keep this file current. See [CONTRIBUTING.md](CONTRIBUTING.md): `tools/check_readme.py` fails the commit if a directory, module or connector is missing here.

## Quick start: from nothing to a working case in five minutes

You need Python 3.10+ and nothing else (one small dependency, PyYAML).

```bash
git clone https://github.com/BehymerTech/public-records-toolkit && cd public-records-toolkit
pip install -r requirements.txt
cp -r examples/sample-case ~/my-case                 # a synthetic case; later, start your own empty folder
python3 -m datastore.ingest ~/my-case                # builds the database from the case folder
python3 -m ui.server --case ~/my-case                # open http://localhost:8770/
```

What to do next, in the order most people need it:

1. **Look around** the sample case: Entities, Timeline, Connections, Findings, Tables. Every page reads the same database.
2. **Collect something.** Connectors page: pick *Diligent Community* or *BoardDocs*, enter a district's public site, save, press Run now. You get a numbered evidence item (hashed original plus text) and people, facts and meeting notes tied to it.
3. **Keep it fresh.** Set the config to Weekly (or Daily for meeting schedules) and leave the server running; see [Scheduling](#scheduling-connectors).
4. **Bring your own material.** Drop CSVs in `config/tables.yaml` (Tables), your reports in `config/documents.yaml` (Documents), `findings.csv` for Findings; `python3 -m datastore.ingest` loads them.
5. **Work the case.** Record findings and claims with their evidence (change the status of one finding, or tick several and change them together, on the Findings page; every change is kept in a history), join duplicate people (names are never merged on a guess; every join is logged and undoable), plot a timeline, and draw connections with a status (confirmed, self-reported, unverified).
6. **Cover your own jurisdiction.** Your state or county almost certainly publishes on a platform one connector can read. See [docs/coverage.md](docs/coverage.md) and [CONTRIBUTING.md](CONTRIBUTING.md); `python3 tools/new_connector.py` scaffolds one.

### Optional setup: read scans and capture pages that need a login

Nothing here is needed to start; add each piece when you reach the step that uses it.

| For | Install | Then |
|---|---|---|
| Reading PDFs and scans in the dropbox | `poppler-utils` (for example `sudo apt install poppler-utils`) and `tesseract-ocr` for scanned pages | Drop files on the Workflows page, or into `dropbox/inbox/` |
| Saving web pages, including pages that need you to be signed in (LinkedIn, Facebook, Instagram, court and agency portals) | The free **ArchiveWeb.page** browser extension from Webrecorder: open the Chrome Web Store, search "ArchiveWeb.page" (publisher Webrecorder), press *Add to Chrome*, and pin it from the puzzle-piece menu. Firefox and Edge have it too, and there is an installable app at [archiveweb.page](https://archiveweb.page) | Open the extension, start a new archiving session, browse to the pages you need while signed in, scroll so everything loads, stop, and press *Download* to save one `.wacz` file. Drop that file on the Workflows page, or into `dropbox/inbox/` |

Why a web capture instead of a screenshot: the `.wacz` keeps the text the browser actually showed (no OCR mistakes), the time of capture, and a replayable copy of the page; the toolkit stores the original byte for byte with its SHA-256 and reads the text for facts. A LinkedIn capture needs no extra setup: the person comes from the profile address in the capture, and their jobs become `employment` facts marked self-reported. The upload box takes files up to 300 MB; copy a larger capture straight into `dropbox/inbox/`. Capture only what you may lawfully view and keep, and respect each site's terms.

Your case folder stays on your machine and is never part of this repository. See [CHARTER.md](CHARTER.md) for what the toolkit will not do.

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
    T5[findings, claims, links,<br/>entity_groups, aliases, comments]
    T6[documents and data_tables]
  end
  SCH["runner/schedule.py<br/>daily, weekly, monthly"]
  CSV[Case CSVs, findings,<br/>ledgers, reports]
  OUT[Web UI pages: people, timeline,<br/>connections, findings, tables, documents]
  S1 & S2 & S3 --> C1 --> RUN
  S4 -->|manual capture| EV
  SCH -->|runs due configs| RUN
  CSV -->|datastore/tables, claims, documents| DB
  RUN --> EV
  RUN --> DB
  EV -->|datastore/ingest.py| DB
  DB --- T1 & T2 & T3 & T4
  DB --> OUT
  T1 -.cites EV IDs.-> T4
  T2 -.cites EV IDs.-> T4
  T3 -.cites EV IDs.-> T4
  T5 -.cites EV IDs.-> T4
```

## Data model

```mermaid
erDiagram
  ENTITIES ||--o{ FACTS : "has"
  ENTITIES ||--o{ FACTS : "related_entity_id"
  ENTITIES ||--o{ ACTIONS : "to / subject"
  ENTITIES ||--o{ BOARD_NOTES : "about"
  ENTITIES ||--o{ ENTITY_ALIASES : "also known as"
  ENTITIES ||--o{ ENTITY_GROUPS : "grouped (Subject, ...)"
  ENTITIES ||--o{ LINKS : "a / b"
  ENTITIES ||--o{ FINDINGS : "about"
  FINDINGS ||--o{ CLAIMS : "evidence for"
  COMMENTS }o--|| ENTITIES : "on any record by type + id"
  EVIDENCE ||--o{ EVIDENCE_FILES : "contains"
  EVIDENCE }o--o{ FACTS : "cited by EV ID"
  EVIDENCE }o--o{ ACTIONS : "cited by EV ID"
  EVIDENCE }o--o{ BOARD_NOTES : "cited by EV ID"
  ENTITIES { text id PK "uuid4" 
             text type "Person, Address, Business, Social"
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
  ENTITY_ALIASES { text alias
                   text source "merge or manual"
                   text source_ref "merge id" }
  LINKS { text kind
          int status "confirmed, self_reported, unverified, rumored"
          text basis
          text urls }
  COMMENTS { text target_type
             text target_id
             text body }
  EVIDENCE { text ev_id PK "EV-NNNN"
             text tier
             text source_location
             text content_md }
  EVIDENCE_FILES { text path
                   text role "original, text, content, metadata"
                   text sha256 }
```

## Aliases

`entity_aliases` holds the other names a person is known by. Joining people saves every name of the joined people that does not exactly match the kept person's name as an alias, so nothing is lost; aliases can also be added by hand. Matching on load uses aliases as well as names: loading a record under an old spelling that was joined away lands on the kept person instead of recreating the duplicate. Aliases are shown on the person's page, searched by the People page, and returned by undo if a join is reversed.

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
| `datastore/` | SQLite schema (`schema.sql`), `intake.py` (new records a source added on its own, held in one NEW-RECORDS Triage list to keep or remove), `addrflow.py` (the address enrichment workflow), `browsersvc.py` (the browser service: Docker + Browsertrix Crawler set up, signed in and run from Settings), `socialcap.py` (full capture of pages that need a login: hand-off, harvest checks, history of what each capture held), `accountchrome.py` (keeps the signed-in account's own notifications, friend requests and chats out of a capture: blocked chat connections, scrubbed page text, a warning for anything left), `evidence_remove.py` (moves a worthless evidence item aside, refusing if anything cites it), `links_tidy.py` (removes repeated automatic links, keeping the original and a restorable copy), `capture.py` (the web capture workflow), `addrtables.py` (other lists searched by address), `county_library.py` (known county sources and templates), `parcels.py` (county parcel-list index: owner, mailing address and sale for any address), `entity_match.py` (which existing records a name probably means), `careers.py` (do two records' pay histories line up), `create.py` (add an entity by hand with the fields its type needs), `findings.py` (finding status changes, one or many, with history), `users.py` (local accounts and login sessions, kept in `datastore/auth.db`, apart from the case data), `enrich.py` (changes the AI pass proposes, each backed by an exact quote: verified high-confidence ones are recorded and can be undone; set `auto_apply: off` in `config/ai.yaml` to review everything), `triage.py` (the Triage audit trail, assignment, urgency and saved filters), `aiqueue.py` (the AI review queue on the Actions list: classify, claim, submit, accept or reject; an AI result is only ever a suggestion), `duplicates.py` (finds entities that may be the same, tags them `duplicate` with the reason, never merges), `social.py` (social media handles as entities: parsing, accounts, owners), `boards.py` (a governing body as an entity tied to its parent), `employment.py` (who works for, or sits on the board of, an organization, derived from pay records, state assignments and roll calls into `employed by` / `formerly employed by` / `board member of` links that tags can use; a signal's `exclude` pattern keeps, for example, a board seat listed as a job from counting as employment), `boardvotes.py` (vote analytics computed from board notes), `photos.py` (photos on entities: type check by content, hashing, storage under the case folder), `tags.py` (tag definitions, the rules that apply them, manual tagging), `query.py` (the entity query language), `edit.py` (hand edits with an edit log), `threads.py` (reads .eml or .mbox exports of a request thread and adds events to the request: submitted, acknowledged, extension, fee estimate, release, denial, follow-up), helpers (`store.py`: IDs, identity matching, facts, board notes), `ingest.py` (case folder to database, manifest verification), `layout.py` (where evidence lives: `evidence/items` or the older `investigation/evidence/items`), `lifecycle.py` (request events, deadlines, who moves next), `names.py` (person-name rules), `merge.py` (join people, and addresses with each other; undo), `addresses.py` (one normal form for a street address, so the same place written several ways is one Address entity; `tidy` joins existing duplicates and never joins the same street under different ZIPs), `normalize.py` (bring an existing database up to the name rules), `claims.py` (findings and evidence-ledger import), `tables.py` (CSV files into SQLite tables), `documents.py` (catalogue of reports and visualizations), and `actions.py` (Markdown tracker import into the actions table, status guessing, manual confirmation) |
| `runner/` | `run.py` (the connector runner: gates restricted connectors, validates output, writes evidence folders, loads facts and board notes; `--config` runs a saved instance), `pipeline.py` (the dropbox: a folder whose files are passed through a chain of connectors automatically, each step logged), `connector.py` (loads and validates `connector.yaml`), `config.py` (discovers connectors, validates inputs, saves and loads instance configs) and `schedule.py` (daily, weekly or monthly runs: due times, retry back-off, relative dates), `runner/secrets.py` (API tokens a connector declares: stored privately in the case's `secrets/` folder, handed only to that connector as an environment variable, never shown or backed up; entered on the Settings page via `ui/api/secrets.py`) |
| `connectors/` | Jurisdiction connectors, one folder each with a `connector.yaml` and a `fetch` entry point. Shipped: `tools/browser-crawl` (a job, runnable once: captures a page that needs a login with a login saved in the browser service and files the `.wacz`), `tools/web-capture` (a job, runnable once from the connectors page: captures a web or social media page as a PDF or HTML and files it through the dropbox pipeline; see Web capture), `ocr-existing` (a job: reads evidence PDFs and images that were saved without text and adds the text beside the original, with its hash in the manifest), `census-geocoder` (standard form, county, tract and coordinates for typed addresses; no key), `address-parcels` (a job: looks up owner and parcel for the case's Address entities in a county GIS layer, a batch per run), `educator-core` (Ohio licensure profile), `diligent-community` (public meeting schedule and document list: which meetings exist, what is posted, whether minutes are up) `boarddocs` (meeting list plus detailed agenda text saved as searchable evidence; no vote parsing yet), `boarddocs-votes` (every motion, mover, seconder, result and roll call from BoardDocs agendas, ready for the Boards page), `backup` (in `connectors/tools/`: a nightly or on-demand backup of the database, settings and photos that keeps the newest N copies), `pay-history` (in `connectors/tools/`: after OCR, finds personnel lines in an HR list or minutes, a name written Last, First beside a dollar amount, and the evidence step loads each as a dated `pay_event` on that person), `pdf-ocr` (in `connectors/tools/`, the folder for jurisdiction-free tools: a pipeline step: text layer first, OCR for scanned pages) and `file-evidence` (a pipeline step: registers a dropped file as evidence), `courtlistener` (federal court dockets, opinions, oral arguments and judges by search; saves the hits as evidence and records no facts, because a name hit is not an identification; a free `COURTLISTENER_API_TOKEN` is needed for anonymous-blocked calls), `rdap` (who registered a domain or IP, when, and through which registrar) and `irs-eo-bmf` (the IRS tax-exempt organizations file for a state: every name match is listed in the evidence, but only an organization whose own name is the term, give or take "The" and trailing words like Inc, Foundation or Club, becomes a Business entity with EIN, address, classification and reported amounts; `near` limits that to cities or ZIP prefixes, `eins` adds a listed match by EIN, and `record_all: true` records every match. A broad word like "st peter" would otherwise add dozens of unrelated organizations, each with its own BIZ- task. `us/charityapi` follows the same rule for its name search), each with a synthetic offline fixture and each checked once against a live public portal. **More sources (automated):** `propublica-nonprofits` (IRS Form 990 filings by organization, no key), `usaspending` (federal contracts and grants by recipient), `sec-edgar` (SEC filings; written from the published docs and not verified live), `fec` (federal candidates, committees and contributions; needs a free `FEC_API_KEY`), `legistar` (Granicus city and county meetings, matters and per-member votes), `civicclerk` (meetings with agendas and minutes), `arcgis-features` (any county GIS parcel or permit layer, refuses to download a whole layer) and `socrata` (open-data portals: checkbook, payroll, contracts). **Captured by hand** (`kind: manual`: exact steps, then upload to the dropbox): `oh/sos-business-search`, `oh/sos-campaign-finance`, `oh/ethics-financial-disclosure`, `oh/auditor-of-state-audit-search`, `oh/checkbook`, `oh/montgomery-clerk-of-courts`, `oh/elicense-lookup`, `oh/attorney-registration`, `oh/voter-lookup` (restricted), `us/county-court-docket`, `us/county-recorder-deeds`, `us/county-auditor-property`, `us/pacer-docket`, `us/records-request-portal`, `us/web-page-capture` and `us/social-profile-capture`.  `_template/` is the starting point |
| `docker/` | `browsertrix/Dockerfile`: one portable file that builds Browsertrix Crawler with a launcher (`docker run --rm prt-browsertrix launcher > prt-browsertrix`). `profile <name> <login url>` signs in once in a browser it opens (this machine only, or the local network with `--build-arg LOCAL_ONLY=false` / `LOCAL_ONLY=false` per run; the page has no password, so it closes after 20 minutes); `crawl <name> <url>` then writes a `.wacz` with the page text unattended, for the social-capture workflow. Tested with the classic Docker builder. |
| `skills/` | Skills for the AI pass and for investigators: `social-capture/` (capture a signed-in social media page with the ArchiveWeb.page extension and a harvest of followers, friends, posts and tags; `scripts/probe.js` checks the login, `scripts/harvest.js` reads the page). Link a skill into `.claude/skills/` to use it. |
| `ui/` | The light web UI: `api/addrflow.py` (run the address workflow, read its last run), `api/capture.py` (a record's web capture history), `api/browser.py` (Workflows > Browser capture), `api/logs.py` (Settings > Logs), `static/pages/browser.js`, `static/pages/logs.js`, `static/capture.js` (the Capture form shared by the Workflows page and the record pages), `static/exemptpick.js` (placing IRS list rows that name a business: on its Lookups tab and its BIZ- task), `api/intake.py` and `static/newrecords.js` (the new-records review on the NEW-RECORDS task), `static/effects.js` (per-browser appearance choices under Settings > Appearance: card width, 75–95% of the window in 5% steps, default 90%, applied before the first paint by `theme-init.js`; and how a completed Triage card leaves the list: fade, old TV switching off (with its duration), slide or none), `static/pages/duplicates.js` (Entities → duplicates page), `server.py` (stdlib server, all addresses, host and origin checks), `jobs.py` (background connector runs), `scheduler.py` (runs due configs while the server is up), `api/connectors.py` (list connectors, view and save configs), `api/runs.py` (Run button), `api/actions.py` (list, confirm statuses), `api/board_notes.py` (votes, events, notes), `api/dashboard.py` (totals), `api/entities.py` (entities and their facts), `api/findings.py` (findings and claims), `api/timeline.py` (dated events for chosen people), `api/tables.py` (CSV data tables), `api/graph.py` (connections graph and recorded links), `api/documents.py` (the case's own reports), `api/comments.py` (comments on any record), `api/help.py` (serves the Markdown help pages), `api/threads.py` (email thread import), `api/share.py` (build a share bundle), `api/social.py` (social handles and their owners), `api/sources.py` (live counts behind Sources and methods), `api/pipeline.py` (the dropbox upload and the generated workflow pictures), `pages/workflows.js` (the Workflows page), `api/activity.py` (one log of connector runs and dropbox files processed), `pages/activity.js` (the Activity page), `api/files.py` (browse and download case folders), `api/boards.py` (boards and their vote analytics), `static/pages/boards.js` (the Boards page), `api/photos.py` (photos on entities), `api/tags.py` (tags and the query vocabulary), `api/edit.py` (edit and delete entities and facts), `api/settings.py` (server info and restart), `api/search.py` (full-text search), `api/evidence.py` (items, text, originals), `api/views.py` (the configured dashboards), `responses.py` (non-JSON replies), `api/_db.py` (shared datastore access), `static/` (shell `index.html`, `markdown.js` (the small Markdown renderer behind Help), `app.js` router, `icons.js` (shared line icons for the menu, tiles, entity types and the connection map), `theme.js` picker and the Settings > Themes browser, `theme-init.js` no-flash loader, `themes.css` palettes, `themes-gogh.json` (the Gogh themes), `chartcolors.css` (fixed chart colours per member), `themes.json`, `style.css` layout, `pages.json`, `pages/dashboard.js`, `pages/search.js`, `pages/findings.js`, `pages/timeline.js`, `pages/tables.js`, `pages/connections.js`, `pages/documents.js`, `pages/entities.js`, `pages/evidence.js`, `pages/view.js` (embedded dashboards), `pages/connectors.js`, `pages/share.js`, `pages/settings.js`, `pages/help.js`, `pages/actions.js`, `pages/board-notes.js`) |
| `packaging/` | `systemd/`: the system unit template `public-records-toolkit-ui.service.in`, the per-user template `public-records-toolkit-ui.user.service.in`, and `install.sh` |
| `docs/` | `help/` (the Help pages: workflows and reference, listed in `index.json`), `coverage.md` (what exists and what is open), `screenshots/` (UI images for this README) and contracts: `contracts/evidence-item.md` (folder format) and `contracts/connector.md` (connector YAML, draft) |
| `examples/` | `sample-case/`: a fully synthetic case (invented names, `ZZ` IDs, `example.org` URLs) used by the tests |
| `tests/` | `test_datastore.py`: identity matching, idempotence, evidence integrity, plus the two repository guards. `test_actions.py`: tracker import and status confirmation. `test_themes.py`: theme completeness and contrast. `test_ui.py`: config API, validation, host/origin checks, static serving. `test_ui_data.py`: Actions, Board notes and Run APIs, restricted gating, all-address host rules. `test_systemd.py`: unit rendering, injection refusal, `systemd-analyze verify`. `test_runner.py`: all three connectors end to end, both evidence layouts, targeted ingest, board-note upserts, dropped identifiers, restricted gating, undeclared facts, unsafe filenames, failed connectors |
| `tools/` | `county_parcels.py` (build, search and check the county tax-roll index), `evidence_tools.py` (verify evidence hashes, export a custody bundle), `reset_password.py` (reset a lost login password from the command line), `freeze_rule_tags.py` (one-time: turn rule tags into ordinary tags and remove their rules), `convert_evidence.py` (one-time conversion of older evidence items to the database format; backs up the database and archives the removed files), `check_case_data.py` (blocks real case data) and `check_readme.py` (keeps this README current) and `render_systemd_unit.py` (fills in the system or user systemd unit) and `new_connector.py` (scaffolds a connector) and `ai_sweep.py` (the 30-minute AI sweep over queued Actions) and `merge_duplicates.py` (merges only the high-confidence duplicate groups and leaves the rest tagged) and `backfill_linkedin_profile.py` (loads facts from LinkedIn captures already saved as evidence) and `import_gogh_themes.py` (turns the Gogh terminal colour schemes into `ui/static/themes-gogh.json`, adjusting colours to WCAG AA) |

## Web UI

```mermaid
flowchart LR
  B["Browser (any device on the network)<br/>ui/static: app.js router, pages:<br/>Dashboard, Entities, Evidence, Actions,<br/>Boards (with Board notes), Connectors, embedded views"] -->|JSON over HTTP| S["ui/server.py<br/>all addresses, port 8770"]
  S --> AC[ui/api/connectors.py]
  S --> AR[ui/api/runs.py]
  S --> AA[ui/api/actions.py]
  S --> AUTH["ui/api/auth.py, ui/who.py (login, users, the signed-in person)"]
  S --> AN[ui/api/board_notes.py]
  S --> AD["ui/api/dashboard.py, people.py, evidence.py"]
  S --> AV[ui/api/views.py]
  S --> ASR[ui/api/search.py]
  ASR -->|FTS5 over stored text| DB
  ASR -->|any FTS5 index you list| IX[("case/config/indexes.yaml<br/>and the index files")]
  AD --> DB
  AD -->|originals, inside the case folder only| EV
  AV -->|reads| VY[("case/config/views.yaml")]
  B -.->|iframe or new tab| X["other dashboards<br/>(Staff Explorer, Datasette, Grafana...)"]
  VY -.lists.-> X
  AC --> CFG["runner/config.py<br/>discover, validate, save"]
  CFG -->|reads| CY[connectors/**/connector.yaml]
  CFG -->|writes| CF[("case/config/connectors/name.yaml")]
  AR --> J["ui/jobs.py<br/>one run at a time, history in case/runs/"]
  J --> R[runner/run.py]
  CF --> R
  R -->|evidence folders| EV[("case/evidence/")]
  R -->|facts, board notes| DB[("case/datastore/case.db")]
  AA <--> DB
  AN --> DB
  SD["systemd unit<br/>packaging/systemd"] -.starts at boot.-> S
```

**Pages**
- **Dashboard**: leads with **what needs you**: Triage tasks waiting on you, AI results to review (with the proposed changes waiting), connector runs and files that failed in the last 7 days, and findings added or changed in the last 7 days, each a link to the list. Below that, totals across the datastore (people by type, official-ID coverage, ambiguous-name buckets, facts, actions by status, board notes, evidence by tier), and a card for every view configured in `config/views.yaml`. The menu groups the pages: **Work** (Triage, Search, Workflows), **Case** (Evidence, Entities, Findings, Documents), **Analyze** (Timeline, Connections, Boards, Share).
- **Social handles**: an entity type, **Social**, for social media accounts. Add one under Entities (*Add a social media handle*) or from a person's or business's page: pick the platform (or paste a profile address and the platform is read from it), enter the handle, and optionally the owner. Each account shows a small coloured platform tile (Facebook, Instagram, X, TikTok, YouTube, LinkedIn and others; simplified marks, not official artwork) in lists and on the owner's page. An account is recorded as `@handle (Platform)` with its platform, handle and profile address. The same handle on the same platform is one account whatever the case or the `@`, and the same handle on another platform is another account; nothing is matched on a guess. Owners are people or businesses, an account can have several (a shared or managed account) and an owner can have many accounts. Each ownership is a connection of kind *account of* with a status (confirmed, self-reported or unverified) and a basis, so it shows on the Connections map and carries a weight like any other link. Databases made before this type existed are upgraded automatically the first time they are opened (every row and reference is kept).
- **What runs when**: nothing heavy runs at launch. Connector runs and tag recomputation are jobs: connectors run on the schedule in their config (daily, weekly or monthly), tags are recomputed after every connector run and whenever `config/tags.yaml` is saved (the server checks every few minutes), and *refresh tags* on Entities does it on demand. Derived files that a case rebuilds from its sources (an index of pay history, a case list) belong in a connector or a loader on a schedule, not in a startup step.
- **Photos**: any entity can have photos (open *Photos* on its page: choose a file, drop one or paste one). JPEG, PNG, GIF and WebP up to 12 MB are accepted, judged by the file's own bytes, never its name (SVG is refused because it can carry script). Files are copied into the case folder under `photos/`, deduplicated by hash, shown as a round picture beside the name and as a small thumbnail in lists, with a caption and where it came from; one is the main photo. `has:photo` finds entities that have one.
- **Tags and the query box**: a tag is a short label on an entity, used as a quick filter and, when marked important, as a callout at the top of its page. Tags come from rules in `config/tags.yaml` (see `docs/examples/tags.yaml`: facts whose field and text match, a type, a link, another tag, having a photo or social account, combined with any / all / none) and are recomputed after every connector run and by *refresh tags*; people can also add a tag to one entity or remove a rule tag from it, and the rules never undo that. On Entities, click several tags to filter (all or any), and type into the search box either plain words or a query: `type:Person and tag:revoked`, `role:teacher and not tag:legal`, `tag:(legal or discipline)`, `name:"Jane Doe"`, `name:Doe*`, `salary >= 50000`, `has:photo`, `source:EV-0123`. Terms side by side mean and; `or`, `not` (or a leading `-`) and parentheses work; a quoted value must match whole, an unquoted one matches anywhere; errors say where. The rules live in the case, so nothing case-specific is in the toolkit.
- **Editing and cleanup**: open any entity and use *Edit this entity* to change its name, description or type (person, business or address; for a social account, its platform and handle). Each fact has *edit* and *delete*, and *Add a fact by hand* records a fact marked as manual. Renaming a person keeps the old name as an alias so it still matches. A fact you correct or delete stays that way when its source is loaded again (the original is remembered as a tombstone). An entity can be deleted only when nothing depends on it (no connections, actions, findings, claims, board notes or facts elsewhere pointing at it); otherwise use Join to fold it into another. Every change is written to an *Edit history* with the before and after values (`datastore/edit.py`, `ui/api/edit.py`).
- **Settings**: shows the version (and a link to the repository, read from the checkout's git remote), how long the server has been up, what started it, the case folder, and whether scheduled connector runs are on. **Restart the server** restarts it from the page, with no terminal and no root password: the server replaces itself with a fresh copy (same process, same arguments), which is why it works the same under systemd, in a terminal or in a container, and picks up new code after an update. Before restarting it checks that the code on disk loads (a broken update cannot take the page down) and it waits while a connector run is writing evidence. Turn the button off with `PRT_ALLOW_RESTART=0`.
- **Dashboard search**: a search box at the top of the Dashboard sends your words to the Search page (full text over the evidence and every configured index; quotes for an exact phrase).
- **Entities** (the menu item that was called People): people, businesses and addresses; search by name, alias or official ID; filter to people with an ID, without one, or in an ambiguous-name bucket. Opening one shows every fact grouped by field with date, source evidence, tier and how it was matched, what refers to it, and its actions and board notes. Evidence IDs everywhere link to the Evidence page.
- **A record in tabs**: **Facts** (every fact by field or by record, and adding one), **Connections and findings** (findings and claims, each linking to the item itself, connections, what references it, accounts, tasks, board activity, the evidence it cites), **Lookups** (web capture, parcels, tax-exempt status, the address workflow) and **Edit** (name and type, aliases, photos, history). Each tab has its own link: `#entities/<id>/connections`, `/lookups`, `/edit`.
- **Join people.** Tick two or more people (the selection survives paging and filtering), choose **Join**, and pick which one to keep. Facts, relationships, actions and board notes move to it, the other names become aliases, and the join is logged under **Merge history** with an **undo** link. A join is refused when the people are provably different: two different official IDs, or two different birth dates or years (birth data is kept for exactly this check). The **Possible duplicates** filter lists people who share a name.
- **Search**: full-text search over evidence with highlighted passages. Words are ANDed, `"quoted text"` is a phrase, `word*` is a prefix; results can be limited to one evidence item and link to it. The built-in index covers the evidence text stored in the datastore (kept current on every ingest). To search an existing large index too (for example OCR of every file), list it in `config/indexes.yaml`:
```yaml
indexes:
  - id: all-files
    title: All collected files
    path: investigation/index/evidence.sqlite   # inside the case folder
    fts: fts          # the FTS5 table (external content over `content`)
    content: chunks   # rowid matches the FTS rowid
    text: text
    files: files      # one row per file
    file_key: file_id # column of `content` pointing at files.id
    ev: ev            # columns of `files`: evidence id, path, kind
    rel: rel
    kind: kind
    loc: loc          # optional: page or position column of `content`
```
Indexes are opened read-only, must live inside the case folder, only plain identifiers are accepted, and a search that runs longer than 12 seconds is stopped.
- **Findings and claims**: *Findings* lists what has been found about whom (category, status, role, issue, detail, who has been told, evidence), filterable and sortable, linked to the person. *Claims* lists the statements the work relies on with a status (draft, supported, disputed, retracted), confidence and the evidence behind each. A claim cannot be marked supported without a basis (how it is known: the document, or the command that was run) and evidence, the same rule an evidence ledger enforces. Findings come from `findings.csv` in the case folder (columns name, state_id, category, status, role, issue, detail, dps_notified or notified, evidence) and claims from an evidence-ledger `evidence-ledger.jsonl` (claim_id, claim, source, command, result, verified_at); both are read by ingest, and claims can also be added in the page. Import by hand with `python3 -m datastore.claims findings|ledger <file> --db <case.db>`. A claim can also name the findings it rests on (search and add them on the claim; a finding shows the claims that rest on it), so the chain claim, finding, evidence can be followed either way.
- **Timeline**: build a timeline by choosing records of any type: people, businesses, addresses and social accounts (pick a type or *Any type*, search by name or official ID, use a quick pick, which lists the records with the most dated facts by type, or use **Plot on timeline** on a record). Then tick which dated fields to plot: dated facts of any kind, other records' facts that point at it (a business filed at an address), board notes about them, their actions, and each action's history. Two more series come from the case's own history and start unticked: when evidence about the record was collected, and when connections to it were added. They are dates of the investigation, not of the events, and are shown in italics. Each record gets a row (non-person rows are labeled with their type) on a shared time axis; marks differ by shape as well as colour, hovering or focusing one shows its date, detail and evidence, and every event also appears in a table below where unticking a row removes it from the chart. A date range narrows the view. Dates given as a year or month are placed mid-period and marked approximate; facts whose date cannot be read are counted but not drawn. Fields with more than 300 rows (such as pay events for a long-serving person) start unticked. The page address holds the selected people, so a timeline can be bookmarked.
- **Tables** (a tab under **Documents**; old #tables links still work): any CSV file in the case can be loaded into its own SQLite table and browsed, searched across every column and sorted by clicking a header (numeric columns, including `$1,250` style amounts, sort as numbers; blanks last). List the files in `config/tables.yaml` (`tables: [{path, name, title, description}]`; a glob such as `deliverables/*.csv` loads each match) and run `python3 -m datastore.tables <case folder>`. Each file becomes table `t_<name>` with every column as text and headers cleaned to lower_snake_case; reloading replaces the table so it always matches the file. Files over 50 MB are skipped and paths outside the case folder are refused.
- **Connections**: a weighted connection tracker. Nodes are people and organizations in colour-coded clusters (groups you assign; the first is the main one), each drawn with an icon for what it is and sized by weight. Lines are connections, and how thick and solid a line is says how well it is documented: **confirmed** (3: a public record or primary document), **self-reported** (2: the subject's own résumé or posts) **unverified** (1: one secondary source, or only being named in the same evidence item, shown dashed) or **rumored** (0.5: hearsay, someone's account of what others say or have seen with no record behind it, shown dotted; it counts in reporting at the lowest weight and its basis should say who said it). A node's weight is how strongly it ties to the focus, the summed weights of its lines to the focus plus a quarter of what passes through its other neighbours; the focus is whoever is in the group named `Subject`, or the people you add, and with no focus the weight is a node's own summed line weights. **Click a node** to dim everything else and see its connections beside the map, strongest first, each with its status, what it is, its basis, sources and evidence links; **Open <name> →** goes straight to the entity's page, every connected name has its own ↗ link to its page, and double-clicking a node (or Shift+Enter on a focused one) goes there directly. Click a line to see why it exists and edit or delete a recorded connection; record a new one from a node's panel (what it is, how well documented, basis, source pages, evidence ids). Filter by documented status and by group, hide light nodes with a slider, find a node by name, drag nodes to rearrange. Below the map is a ledger of every visible connection, sortable. **Add from the records** (or **Expand from the records** on a node, or **Show connections** on a person's page) adds what the records tie to someone: relationships stored in records, requests and outreach, and shared evidence items (items naming more than 25 entities are ignored; sharing an item is not a relationship). Recorded connections live in the `links` table and groups in `entity_groups`; comments can be attached to nodes and connections. The layout is computed in the browser with no graph library and nothing is fetched from outside. The map fits the screen at any size: drag the background to pan, scroll or pinch to zoom, and use the + , − and Fit buttons. On a phone the menu scrolls sideways, tapping a node centres it and shows its panel below the map, and the buttons are touch-sized.
- **Documents**: the case's own reports, profiles, sweeps and visualizations (Markdown, HTML, PDF, images), catalogued with a title, group, type and date, searchable by full text, and opened in the page. List what to include in `config/documents.yaml` (`documents: [{glob, group}]`, globs relative to the case folder) and run `python3 -m datastore.documents <case folder>`; reloading updates entries and drops files that are gone. Markdown opens as plain text. An HTML file opens in a sandboxed frame that may run its own script but cannot reach the network, this site or other pages; an SVG opens as text; everything is served only from inside the case folder.
- **Share**: pick people (or start from *Share* on a person), tick the facts to include, and build a bundle: a Markdown summary where every fact cites its evidence, a manifest of SHA-256 hashes, and the original documents those facts cite. Birth dates are left out unless you ask. Then send it yourself: download the zip and attach it, copy the summary, open your email app with the summary filled in, or use the device share sheet where the browser has one. The toolkit never sends anything, and the preview reminds you to check that the recipient should have it and the sources allow it. Limits: 300 facts, 40 evidence items, 100 MB (raise it to 500 MB with the size limit box when the zip is downloaded rather than mailed). **Saved shares:** give the share a title, a write-up and a list of evidence ids (one per line, each with a note on why it is there; evidence alone is enough), then *Save as a share*. The zip is built once and kept in the case's `shares/` folder, so what you sent can be shown again exactly; saved shares are listed at the bottom of the page with a hash, *Download zip* and *Delete* (two clicks).
- **Request threads**: under the Triage table, *Import an email thread* reads a folder of `.eml` files (or one `.mbox`) that you exported into the case folder and adds each message to the right request's history. A message is placed by the request's thread or portal reference, by replying to a message already placed, or by the ref you name; anything else is listed as unmatched and never guessed. The event kind (acknowledged, extension, fee estimate, release, denial and so on) is a suggestion from the wording and says so. Re-importing adds nothing twice, and nothing is ever sent. Also `python3 -m datastore.threads <case> <path> --me you@example.org [--action REF] [--dry-run]`.
- **Help**: the last page in the menu. It opens on this README, rendered straight from the Markdown file, with the other pages beside it: suggested **workflows** (start a case, watch a public body, keep people straight, findings and claims, records requests, connections) and reference (connector contract, coverage, contributing, charter). Pages are plain Markdown listed in `docs/help/index.json`; to add one, copy `docs/help/_template.md` and add a line to the index (see `docs/help/README.md`). Nothing is compiled.
- **Comments**: any record can carry comments: a person or organization, an action, a finding, a claim, an evidence item, a document, a board note, a data table or a recorded link. Comments live in their own `comments` table keyed by record type and id (not in the record's own row), so they survive reloads and rebuilds of the data, appear the same way on every page, and follow a person when people are joined (undo gives them back). They have an optional author name, can be edited or deleted, and are shown on the person, action, evidence and document pages and under each finding, claim and connection.
- **Evidence**: search items by ID, title, source or summary, optionally inside file text; open one for its summary, files with hashes, a text preview, the original (captured web pages are shown as plain text in a sandbox, never run) and what cites it. Files outside the case folder are refused. **Send to triage** (on each item, and as a Triage column in the list) queues the item's review task `DOC-<EV id>` for the AI pass, adding it or reopening it, with an optional note the AI reads first. The write-up opens with a summary of what is new, lists the facts, findings and connections the text supports (each quoted), notes conflicts with the case, and ends with next steps. Its proposed changes wait in Triage to be accepted or dismissed. Items collected in the last three days still get the task on their own. When a write-up is waiting, the list sends you to Triage to review it rather than replacing it.
- **Employer tags**: `config/employers.yaml` names an organization (with its aliases), what counts as evidence someone works there (for example a dated pay record or a state assignment), and how recent counts as current; boards are read from recorded roll calls. After every connector run, tag refresh and edit of that file, each person with evidence gets one `employed by` (recent) or `formerly employed by` (older; this does not say when they left) link to the organization, and board members get `board member of` / `former board member of`. Tag rules then use `link: {kind: employed by, to: <organization name, alias or id>}`, so a staff pull or educator lookup tags people automatically. Links the toolkit makes are marked `auto:employment`; links you add by hand are never changed or duplicated, and a roll-call name shared by several people is skipped, not guessed.
- **Deceased**: a person tagged `deceased` is removed from the Boards page (member lists, the heat map and the per-member charts); the vote totals and history still count the ballots they cast.
- **Connections map**: opens full width, showing only people and organizations with 2 to 50 connections (both limits are sliders above the map), with a *Full screen* button that keeps the detail panel beside the map.
- **Logs**: the *Logs* tab under Settings shows the log of what ran and what was processed, newest first: connector runs (started from the page, by the schedule, or from the command line; failures show their error), and every file a dropbox workflow took in with its evidence ID. Filter by kind, outcome or text. *Findings* and *Claims* now show the date each was last updated.
- **File previews**: on an evidence item's file list and on Search, *Browse files*, a *preview* button shows the file on the page: PDFs in the browser's own viewer, images, CSV and TSV as a table (first 500 rows), Markdown rendered, JSON and other text as text. HTML is never rendered (it is shown as text), because a saved web page could run scripts. A PDF is shown without the sandbox only if its bytes really start with `%PDF-`; every other file keeps it. The code is `ui/static/preview.js`.
- **Address enrichment workflow** (a new Address, or *Run address workflow* on any address page): (1) confirm the county, from the address's `county` fact or by asking the free Census geocoder (no key; it also returns the standard address, tract and coordinates; the USPS address API needs registration and does not return the county), or set it by hand on the page; (2) find that county's source in `config/county-sources.yaml`; (3) search the address; (4) compare each owner (county LAST FIRST order, `AND` and `/` co-owners, Ltd/LLC ignored) with the people and businesses already in the case, and the owner's mailing address with the case's addresses; (5) save the county's answer as an evidence item and put the findings in ONE Triage task (`ADDR-n`) as changes to accept or dismiss: the owner, parcel, mailing address, sale and value facts on the address, and an "owner of the property at" link from each matched owner. Nothing is added until someone accepts.
  - *Sources*: a CSV (or zip of one) is indexed once (`python3 tools/county_parcels.py CASE build --source-id ID`, about 15 seconds for 250,000 parcels; the page also has a build button through `POST /api/address-workflow/build`); a live ArcGIS layer (`type: arcgis`, `layer_url`, field names recognised or given in `fields`) or JSON web service (`type: json`, `url` with `{address}`/`{street}`/`{number}`/`{zip}`, `records_path`, `fields`, optional `headers`) is searched one address at a time. `python3 tools/county_parcels.py CASE library` lists known sources and fill-in templates and `add LIBRARY-ID --county Lucas --state OH --fips 39095` writes one into the case's YAML.
  - *Freshness*: each source reports its index age (`stale_days`, default 90) and whether a newer file than the indexed one exists (`county_parcels.py CASE status`, and a warning on every address page).
  - *Change detection*: each run stores the owner lines it saw. When a source is rebuilt, addresses are run again quietly; if the owner is different, a task proposes `county_owner_changed` (was X; now Y). An address stuck on "no source" is retried once a source for its county exists.
  - *Other lists*: `config/address-lookups.yaml` names further CSVs searched by address (tax-exempt organizations, say; `county_parcels.py CASE build-lookup`). Their hits are listed in the evidence and become proposed links only for names already in the case.
  - *PO boxes* are never looked up or geocoded: the address gets `address_use: mailing address only (PO box)` and the run ends as `mailing-only`. A parcel owner's mailing PO box is still compared with the case's PO box addresses. A list in `address-lookups.yaml` may set `county:` (it is searched only for addresses in that county), `list_all: false` (only names already in the case are written into the evidence, the rest are counted: use it for a voter file) and a list of headings for `name` (`[FIRST_NAME, LAST_NAME]`). Date of birth, party and voting history are never read.
  - *Automatic runs* are quiet: a task appears only when an owner, registrant or mailing address connects to the case or the owner changed; otherwise just a row in `address_workflow` (at most 3 addresses per refresh). A case can turn them off (checkbox on the address page, `config/state/address-workflow.json`); the button always works.
  - *Reverse*: a person or business page can look up the parcels the county lists show them owning (`GET /api/entities/ID/parcels`; a lead only) and add an address to the case from the result.
  The AI pass is also given the county's record for every street address written in a task's evidence (`county_parcel_records`), to cite as the county parcel list and to treat an address match as a lead, not proof of who lives there.
- **Naming a record that is not there exactly**: when an AI change names a person or business and no record has exactly that name, the change offers the records the name probably means, best first, and a person picks one (or creates a new record of a chosen type). A legal ending never keeps names apart (Novars Creatives matches Novars Creatives Ltd.; Acme Inc matches Acme LLC), a name with one extra word or one letter spelled differently is offered lower, and directions such as North and South are not treated as spelling. Nothing is matched automatically; the choice is the person's.
- **Corroboration on the entity page**: the same value recorded from more than one source (same field, value ignoring case, date and related record) is shown as one line with every evidence item listed, the tiers and how each was matched, and a **corroborated** badge when more than one distinct evidence item supports it. The **N sources** button opens the individual facts, each still editable and deletable. Nothing is merged in the data: the grouping is only how the page shows it.
- **Revoked exemptions**: absence from the current exempt-organization lists (`us/irs-eo-bmf`, `us/charityapi`) does not say why an organization is missing. `connectors/us/irs-auto-revocation/connector.yaml` reads the IRS Automatic Revocation of Exemption list (organizations that lost exemption by not filing three years running) for your EINs and names and files the revocation date, posting date and any reinstatement as facts, only when new or different. Watch a nonprofit with both kinds of connector.
- **New records are reviewed, not just added**: when a connector or a dropped file brings in a person or organization the case has never seen, the record is made (with its facts) but held in one list on the Triage task `NEW-RECORDS` ("Review N new records added automatically"). Each row shows where it came from, its first facts and anything worth a look (not a person's name, the same name as an existing record, close to an existing person). Select rows and *Keep selected* or *Remove selected*; *Select the flagged* picks the likely noise. Until a record is kept it is not checked against the IRS lists, not looked for in new documents and opens no identity-check task. Removing deletes the record with its own facts (logged in its edit history) and refuses one anything else now depends on. A record found by a state educator ID is never held. Separately, a name a "Last, First" table reader produces from a place, a weekday or a job title ("Riverton, OH", "Analyst, Human Resources") never becomes a person, and a tax-exempt lookup opens no document review of its own (its BIZ- task holds what it found).
- **Business exemption check**: every new Business is looked up automatically (`datastore/bizflow.py`): by its EIN if the case holds one, else by name (Inc/LLC and punctuation ignored, state must agree when both are known; a business with no address on file takes the case's home state, the one state its `config/county-sources.yaml` names, so "Montgomery County" is not matched to an organization of that name in Texas, and chapters elsewhere that name it are not offered), in the IRS Automatic Revocation of Exemption list and, when a key is set, CharityAPI.org's current listings. Quiet when nothing matches. A match is saved as evidence and opens ONE Triage task (`BIZ-n`) with the EIN and dates as facts and, for a revocation that has not been reinstated, a finding (`tax-exempt-status`) to accept or dismiss. Up to 5 new businesses are checked per refresh; the revocation list is kept in the case and re-fetched only when the IRS's ETag changes. The whole life is followed: once a day the IRS list is asked about (a quick "not modified" most days) and, when it changed, every checked business is compared again in one pass; a Triage task opens only for a change (not on a list -> listed or revoked, listed -> revoked, revoked -> reinstated, listed -> no longer listed), with the dates as dated `irs_exemption_event` facts (recognized, revoked, posted, reinstated) that plot on the Timeline. A Business page shows its status and has a *Check tax-exempt status now* button.
- **Which organization is it?** Only the IRS's own name for an organization (or its EIN) attaches a revocation to a business. A list row that names the business only in its secondary (care-of) name, such as a chapter operating at a university, or whose name contains the business's whole name, such as its foundation, is not attached. These rows are collected in one Triage task ("Choose the record"). For each one, on the task or the business's Lookups tab, you choose: this business itself, a new business record named as the IRS lists it, another business already in the case, or not related. The check then runs on the record you chose, and a link to the original business is proposed. A row you have placed is not raised again.
- **Swappable sources**: connectors that answer the same question emit the same fact fields in the same formats (a test enforces it), so one can replace another in a saved config by changing its `connector:` line. Nonprofit lookups: `us/irs-eo-bmf` (reads the IRS's yearly CSV) and `us/charityapi` (the CharityAPI.org API; key under Settings, API tokens). A connector that declares `known_businesses: true` is given what the case already holds for each business with an EIN and reports `unchanged` (nothing is filed, nothing reaches Triage) unless a record is new or differs; `us/charityapi` first looks up the Mozilla Foundation and stops with an error if the answer is wrong, so a bad or test key is never mistaken for "no results".
- **Only what is new**: a date input can be `{last_run}` (the default for new configs on connectors that read by date: CourtListener `filed_after`, BoardDocs/BoardDocs votes/Diligent `from`, Legistar and CivicClerk `since`). The first run looks back as the connector's `initial` window says (CourtListener: 10 years; BoardDocs and CivicClerk: a year; Legistar: 90 days); every later run reads only from the date of that saved config's last **successful** run (a failed run does not move it; a one-off Run has no history, so it uses the look-back). CourtListener returns the newest hits first when it is date-limited and records nothing when no new case matches. A connector opts in with `since_last_run: true` and `initial:` on a date input in `connector.yaml`; typing a date or `{today-30d}` still overrides it.
- **Managing duplicates**: **Entities → Manage possible duplicates** (`#entities/duplicates`) lists the records the duplicate check links, grouped by partner: a record and everyone it may duplicate form one group, with the match reasons, each record's state ID, birth year and fact count (the identified record leads), and any conflict that would block a join. Choose which records to include and which to keep, then **Join selected**, or choose **Not duplicates** to remove the tag from them for good. Each pair also shows what the records' pay histories say (`datastore/careers.py` compares their `pay_event` lines): the same line under both names from different documents, or several continuing lines at the same place, means the histories **line up**; two lines on one date in the same document hint at **two people**. **Join groups whose pay histories line up** joins every group where all pairs line up and nothing blocks the join, after you confirm the count. Joins are logged and can be undone under Merge history.
- **Documents become facts on their own**: when a file is dropped (or pasted, or captured) it is read, OCR'd if needed, recorded as evidence, and the registering step also checks the text against the people and businesses the case already holds. Where a document names one of them by its exact full name (and no other record has that name) it adds a `mention` fact to that record, with the sentence it appeared in and a reference to the evidence item. A name shared by two records is never matched, and a roster that names more than 40 records is not attached one by one. The AI pass is shown what was attached and checks each match; the typed facts and links it proposes (with an exact quote) wait on the task as "Changes by the AI pass", where each can be approved or dismissed on its own, all of a task's verified ones at once ("Approve all"), or for many tasks through the bulk bar. Approving records the fact the normal way: the evidence id, its source address and tier travel with it.
- **Watching people by tag**: the Ohio educator connector takes a `tags` input (for example `OEDW-Watchlist`). It looks up everyone carrying the tag: by the state ID on their record, or by name when they have none (only if exactly one educator has that name; otherwise it says so and asks for the ID). It fetches only records the case does not already have, and when nothing is new it records nothing. Other connectors can do the same by declaring `tag_people` and `incremental` in `connector.yaml`.
- **Evidence on disk and in the database**: a newly collected item keeps only its original files in `evidence/items/EV-NNNN-slug/originals/`. The summary, extracted text, hashes and chain of custody are database rows (shown on the item page as Files and Chain of custody). **Export custody bundle** on an item builds a zip with the originals plus a generated manifest, `source.json` and `chain-of-custody.md` when you need to hand it over. Back up `datastore/case.db` with the case. Older items can be converted once with `tools/convert_evidence.py <case> [--dry-run]`: it checks each original against the item's manifest (an item whose original changed is skipped and reported), loads the record into the database, archives the removed files in `datastore/legacy-evidence-files-<date>.zip`, and copies the database first. See `docs/contracts/evidence-item.md`.
- **Reading old evidence**: `tool-ocr-existing` is a job that finds evidence items with an original PDF or image and under 200 characters of text, runs the same OCR as the dropbox, saves `text/<name>-ocr.txt` in the item, adds it to `manifest.csv`, notes it in `chain-of-custody.md` and re-indexes the item for Search. Originals are never touched, an item already tried is not retried (name it under `redo` to force one), and a batch per run keeps it from tying up the machine.
- **Secretary of State filings**: for Ohio business filings the `tool-sos-filings` pipeline step reads the receipt and filing-history lines (date, 12-digit document ID, what was filed) from the OCR text and loads each as a dated `sos_filing` fact on the Business that already carries that entity number, so the Timeline can plot incorporation, amendments and agent changes. If the entity number is missing or ambiguous it attaches nothing.
- **Web captures (WACZ)**: the best way to save a page that needs a login, such as a LinkedIn profile, is the free ArchiveWeb.page browser extension (Webrecorder): it records the page in your own signed-in browser, keeps the rendered text with a timestamp, and exports one `.wacz` file. Drop that file in the dropbox: the text step reads the page text from `pages/pages.jsonl` (no OCR, no screenshots; the archive itself is kept byte for byte as the original), and the LinkedIn step takes the person from the captured address. Record with page text on. A capture over 300 MB can be copied straight into `dropbox/inbox/`.
- **LinkedIn profiles**: for a saved LinkedIn page (a capture whose file name carries `linkedin.com/in/<name>-<id>`) the `tool-linkedin-profile` pipeline step reads the OCR text and loads each dated job as an `employment` fact on the person named in the address, plus the headline and the connection and follower counts. It is self-reported (T3), tied to a person by name only, and writes nothing unless the name and an Experience section with dated jobs are both found. A headline that disagrees with the job list is flagged in the evidence note, never silently resolved.
- **Web capture** (one workflow, many entry points): `datastore/capture.py` checks the address (http or https only; a host on this machine or a private network is refused), reads the page, compares the fingerprint of its visible text with the last capture of the same address (unchanged: a check is logged and nothing is filed), keeps a readable copy (a PDF printed by headless Chrome or Chromium when one is installed, so scripts run; otherwise the page as sent; `WEB_CAPTURE_BROWSER` names a browser), puts it in the dropbox with its source address and capture time so it goes through the normal pipeline (hash and duplicate check, text, names the case holds, review task), and, when started from a person, business or social account, adds a `captured_page` fact (address, date, evidence item). Every attempt is a row in `web_captures` (filed, unchanged, duplicate, queued, failed, plus a warning for an empty or login-wall page). It is the connector `tool-web-capture` (kind job, `once: true`), so it appears on the Connectors page, can be run once there, from the Capture box on the Workflows page, and from the Web capture block on a record (which suggests its `profile_url`, `website` or `url` fact). Saved as a config with a schedule it is a page monitor: it files a new item only when the page's text changed. A platform-specific monitor (API-based) would be another connector that calls the same `capture.run` or files its own evidence. A page that cannot be rendered fully (empty, a login or sign-up form, a script or browser check, an HTTP error) is rejected, not filed: status `rejected`, note "could not be captured programmatically", the reason in the warning (checked on the page as sent and again on the text of the printed PDF); use a manual capture while logged in for those.
- **Pages that need a login (social media capture)**: the plain web capture cannot read Facebook, Instagram, LinkedIn, X, TikTok and similar. It fails that capture (nothing filed, note "could not be captured programmatically") and, when the failure is down to a login, opens ONE Triage task `CAP-n` for the AI pass (`datastore/socialcap.py`; asking again while the task is open adds nothing). The task carries a `social_capture` plan and the `social-capture` skill (`skills/social-capture/SKILL.md`): in the investigator's signed-in Chrome, check the login first (`scripts/probe.js`; not signed in = stop, nothing is typed, the task fails with the reason), record the page with the ArchiveWeb.page extension (the investigator starts and stops the recording and downloads the `.wacz`; browser automation cannot click toolbar extensions), scroll and read every visible follower, following, friend and post (date, text, tags, hashtags, location; `scripts/harvest.js`), then `python3 tools/social_capture.py ingest CASE --url URL --harvest FILE [--wacz FILE] --entity ID --task CAP-n`. Ingest (deterministic) refuses a harvest taken while signed out or that is a login wall, files the `.wacz` and a text capture report as evidence with the capture date, records what each capture held (`social_items`) so the next capture marks what is `[new]`, adds the `captured_page` fact with the date, and proposes links to records the case already holds (Followed by / Follows / Friends with / Tagged in a post by / Family: relation, stated in a post): every one waits in Triage for acceptance, and the AI pass adds judgment (family statements, near-matching names). The first capture is complete; later ones (`plan` says `incremental` and gives the last capture date) go back only to that date, always re-read the people lists, and are filed as their own dated evidence items, so the history builds up. A record's Web capture box shows the last capture date and any waiting task. Without the extension recording (unattended pass) it files the page text only and says so.
- **Browser service (no terminal)**: Workflows > Browser capture sets up everything the login-protected capture needs. It checks Docker, builds the image from `docker/browsertrix/Dockerfile` with one button, and lists the saved logins. "Sign in" opens a browser inside the container, shown in the toolkit page itself (so it also works from another computer when "Allow the sign-in browser on the local network" is on; the crawler puts no password on it, so it is off by default, only reachable on 127.0.0.1, and closes by itself after the set minutes). "Save this login" stores the profile in the service's folder (default `~/.local/share/public-records-toolkit/browser`, outside the case), "Test" captures a page with it and says whether it still works. Name a login after the site (`facebook`, `instagram`, `linkedin`, `x`, `tiktok`): when the plain web capture is refused for a login, a saved login for that site makes the toolkit run the crawl itself, file the `.wacz` as evidence with the capture date. The saved login's own activity is kept out (`datastore/accountchrome.py`): the crawl does not load the account's chat and realtime connections, the account's notification, friend-request and chat panels are removed from the page text before filing (the archive's page list and its hashes are updated; the raw records inside the `.wacz` are not changed and, on Facebook, still hold the account's notifications, so keep it internal), and anything that still points at the signed-in account is named as a warning on the capture. Only a separate investigation account with no personal contacts keeps them out entirely. The toolkit then files the capture (a `captured_page` fact) and reviews it once, as the evidence item's own `DOC-EV-n` task, which also reads the page for followers, tags, friends and family statements and proposes links. No Triage task `CAP-n` is opened when the saved login captures the page; one is opened (for a person, not the AI pass) only when there is no saved login or the crawl fails, and it closes itself when the page is captured. The service is a small manager (`datastore/browsersvc.py`), not a connector run, so a sign-in left open does not block other jobs; the capture itself is the `tool-browser-crawl` connector (Connectors page). Setup (local network on/off, minutes, folder, image, time limits) is saved in `config/state/browser-service.json`. Every docker command and the crawler's output go to `runs/browser-service.log`, shown with the dropbox and connector logs under Settings > Logs. Changes need an administrator once accounts exist.
- **Addresses**: an Address entity is matched by its normal form (house number, street, type, ZIP), so "1831 Examplewood Dr., Riverton" and "1831 Examplewood Dr 45406" are one place unless the ZIPs differ. Enrichment passes tidy duplicates automatically; each join is logged and undoable like a person join. `us-census-geocoder` adds county, census tract and coordinates, and `tool-address-parcels` (with `us-arcgis-features`, which takes several addresses in one run) adds the assessor's owner and parcel.
- **Backups**: the `tool-backup` connector is a *job*: a maintenance task on the case itself that records no evidence. Save it on **Connectors** like any other (for example `backup-nightly`, run automatically *daily* at *02:00*, keep *3*). Each run makes `backups/backup-YYYYMMDD-HHMMSS/` with the database (copied with SQLite's online backup, so it is consistent while the server is running, and checked before anything old is removed), `config/` and `photos/`; add `evidence` or `dropbox` to *include* to copy those too (large; files unchanged since the previous backup are hard-linked to it instead of copied again, so after the first copy a nightly evidence backup is quick and takes little extra disk, and editing a live file never changes an existing backup), and set *dest* to a folder on another disk to survive a disk failure. After a good backup only the newest *keep* backups (default 3) are kept; the connector only ever deletes folders it made itself. To restore the database, stop the server, copy `case.db` from a backup over `datastore/case.db`, and start it again.
- **Workflows and the dropbox**: drop a PDF, a scan, a saved web page or a text or CSV file on **Workflows** (or paste it, or choose files). It is read (the text layer first, OCR only for pages that are scans), kept byte for byte as an evidence item with its extracted text and SHA-256, and filed under `dropbox/processed/`. **A zip** is unpacked first: each file in it the dropbox can read goes through as if dropped on its own, and its chain of custody names the zip (with the zip's SHA-256) and the entry it came from; files of other kinds, zips inside the zip, system clutter (`__MACOSX`, hidden files) and a toolkit share bundle's own `SUMMARY.md` and `MANIFEST.csv` are skipped and listed in the log line for the zip. The zip itself is kept in `dropbox/processed/` and is not an evidence item, so re-uploading a share adds only what the case does not already hold. A zip that is password-protected, holds more than 1,000 files, would unpack to more than 2 GB, has an entry pointing outside its own folder, or cannot be read is refused whole (nothing from it is filed) and goes to `dropbox/failed/` with the reason; an entry compressed far beyond an ordinary document (a likely zip bomb) is skipped. A file with the same content as one already filed goes to `dropbox/duplicates/`; one that cannot be read goes to `dropbox/failed/` with the reason and a *try again* button. Files are processed right after upload, and the scheduler also sweeps the dropbox every few minutes. The steps are ordinary connectors chained by a pipeline definition (`config/pipelines/pdf-dropbox.yaml`, created the first time), so you can add a step (for example a text-to-facts extractor) without touching the code. The page also draws a picture of every workflow, generated from your saved connector configs, the pipelines and the run history, so a new config shows up on its own. **Create or edit a workflow** on the same page: choose which file names it takes and the connectors it runs, in order (inputs as name=value lines, with placeholders such as `{file}` and `{work_dir}`); it is checked before it is saved (known connectors and inputs, at least one stage that records evidence) and applies to the next file.

```mermaid
flowchart LR
  D["dropbox/inbox<br/>(drop, paste, upload)"] --> O["tool-pdf-ocr<br/>text layer, else OCR"]
  O -->|"text in dropbox/work"| H["tool-pay-history<br/>name + dollar lines"]
  H -->|"pay_events.json"| S2["tool-sos-filings<br/>date + document ID + filing lines"]
  S2 -->|"sos_filings.json"| P2["tool-linkedin-profile<br/>LinkedIn jobs + headline"]
  P2 -->|"linkedin_profile.json"| E["tool-file-evidence<br/>original + text + SHA-256 + pay, filing and profile facts"]
  E --> EV[("Evidence item EV-NNNN")]
  E --> P["dropbox/processed"]
  O -.->|"cannot read"| F["dropbox/failed<br/>+ reason, try again"]
  D -.->|"same content"| U["not stored: logged as a duplicate of EV-NNNN"]
  EV --> S["Search and Evidence pages"]
```

- **Workflows, Connectors tab**: pick a connector, fill its declared inputs, and save them as `config/connectors/<name>.yaml` in the case workspace (or reopen one: `#connectors/<config name>`). For a saved config the **Run now** button starts a background run, polls until it finishes, and shows the evidence ID and counts plus recent runs. Restricted connectors need a ticked acceptance box, and the server enforces it too. Secrets are never stored in configs. Runs are serialized (evidence IDs are allocated one at a time); a second run of the same config is refused while one is queued or running.
- **Triage** (formerly Actions): records requests, outreach, drafts and follow-ups, filtered by status, kind or text. Statuses are guesses from the tracker wording and are labeled as such until you change one in the row, which marks it confirmed and keeps it across re-imports. A task you mark complete leaves the list at once, with the effect chosen under Settings > Appearance (fade, old TV switching off, slide, or none; a per-browser choice; the old-TV effect has a duration slider, 0.16 to 1.6 seconds, default 0.45) (a one-line note with *Undo* stands in for it for a few seconds), unless the Status filter includes completed tasks; the tiles show open tasks only. Sending a task to the AI pass (the row link, the *send it to the AI pass* switch, or the bulk action) takes it off the list the same way, with *Undo*, and moves a New task to Pending, since it is now waiting on the AI; the history records the change.
  **Lifecycle.** Open an action to see and record its history: submitted, acknowledged, extension notice, fee estimate, status update, clarification request, partial or full release, denial, your follow-ups and complaints, closed. The event types come from the patterns in real Ohio and Michigan request threads. Each action also carries a due or expected date and where it comes from (statutory, agency-stated, requested, your own), the law that applies, a next step, last contact, and the portal or email-thread reference. Michigan FOIA gets suggested deadlines (5 business days, one extension of up to 10, weekends skipped, holidays not known); Ohio R.C. 149.43 sets no fixed day count, so none is invented. The list shows age, due date and a phase (waiting on agency, your move, not sent, to do, closed) and flags what needs attention: overdue, a fee decision or reply owed, a release to review, a denial to decide on, or 14 days with no activity. Recording a "submitted" event moves a new action to pending, "closed" completes it, and a Michigan "extension" event moves the due date.
- **Browse files**: on the Search page, *Browse files* lists the case's evidence, investigation and deliverables folders (or the roots in `config/browse.yaml`), opens a file, or downloads any selection of files and folders as one zip. Config, run history, the datastore and hidden files are never offered; paths are resolved and must stay inside a root; HTML, SVG and scripts are always sent as downloads.
- **Boards and vote analytics**: a board is an entity (type Business, marked `entity_kind: board`) tied by a `part_of` fact to the body it belongs to, such as a school district or a county. Votes, events and notes carry a `board_id`, so one case can hold several boards and several sources for each; a connector files its notes under a board by naming it (`"board": "Example School Board"`, see `docs/contracts/connector.md`), and the Boards page can assign notes that were loaded without one. Nothing is copied: the analytics read the votes and roll calls already in board notes. The Boards page shows a pairwise heat map (who votes the same way as whom, or against whom, in a period or during a leader's term), a trend line for one member (rolling or by quarter) with events and terms of office marked, per-member profiles (with the majority, alone, abstained, moved, missed), and the motions with their full roll call behind every number. Figures are on split votes only; coincidence is not coordination.
- **Boards, Board notes tab**: votes, recorded events and analyst notes. Filter by kind, date range or text, page through, and open a row for its text, mover, seconder and roll call.

**Names.** Every person's name is normalized when it is loaded: `DOE-POE, JORDAN` and `Doe-Smith, Jordan` both become `Jordan Doe-Smith`, `Fenwick Jr., Richard` becomes `Richard Fenwick Jr.`, and `mcdonald, shawn` becomes `Shawn McDonald`. Text already in mixed case is trusted (`DeShawn` stays). The name as the source wrote it is kept (`raw_name`). Matching uses a key that ignores case, accents, punctuation, hyphens and "Last, First" order, so formatting variants of one name land on one person; it keeps suffixes (Sr. and Jr. differ) and never guesses at nicknames, initials or misspellings. Same-name people with different official IDs stay apart and name-only rows still go to an ambiguity bucket, as before. For a database made before these rules run `python3 -m datastore.normalize <case folder>`: it renames, then joins people who differ only in formatting (logged and undoable) and leaves identical-name and conflicting-ID pairs for you.

**Other dashboards.** List them in `config/views.yaml` in the case workspace and they appear on the Dashboard:
```yaml
views:
  - id: staff-explorer
    title: Staff Explorer
    description: Search and chart the case files
    type: embed                    # embed = shown inside this UI; link = opens in a new tab
    url: "http://{host}:8765/"     # {host} becomes the name or address you used to reach this UI
```
Only `http` and `https` addresses are accepted. Some tools refuse to be embedded; use `type: link` for those. A ready-made dashboard service such as Datasette can be listed the same way, and the toolkit does not depend on it.

**Sorting.** Click any column header on Entities, Evidence, Actions or Board notes to sort by it; click again for descending, a third time to return to the default order. Sorting happens on the server across the whole result (not just the visible page), from a fixed list of columns per page, and empty values sort last.

The UI is a stdlib server plus plain ES modules: no framework, no build step. A page is one file in `ui/static/pages/` listed in `pages.json`; an API is one module in `ui/api/` with `register(routes, ctx)`.

| Actions | Board notes |
|---|---|
| ![Actions page, Neon Night theme](docs/screenshots/actions-neon-night.png) | ![Board notes page, Neon Night theme](docs/screenshots/board-notes-neon-night.png) |

### Network access
`python3 -m ui.server --case <case>` listens on **every address** of the machine (IPv6 `::` is dual-stack and also takes IPv4; it falls back to `0.0.0.0` without IPv6). Browse to `http://<any of the host's IPs or its hostname>:8770/`. The Host header must be an IP address, `localhost`, the machine's hostname, or a name added with `--allow-host` (or `PRT_ALLOWED_HOSTS`), which blocks DNS-rebinding pages. There is no login: whoever can reach the port can use the UI. `--host 127.0.0.1` limits it to the local machine.

### Run at boot (systemd)
`packaging/systemd/` holds the unit template (`public-records-toolkit-ui.service.in`) and `install.sh`. `tools/render_systemd_unit.py` fills in the user, paths and Python.

System service (needs root; sandboxed to the case folder):
```bash
sudo packaging/systemd/install.sh --user <you> --case /path/to/case     # writes the unit and /etc/default/public-records-toolkit-ui
sudo systemctl enable --now public-records-toolkit-ui                    # start now and at every boot
journalctl -u public-records-toolkit-ui -f                               # logs
sudo packaging/systemd/install.sh --uninstall
```
Per-user service (no root; `public-records-toolkit-ui.user.service.in`):
```bash
packaging/systemd/install.sh --user-service --case /path/to/case         # writes ~/.config/systemd/user/ and ~/.config/public-records-toolkit/ui.env
systemctl --user enable --now public-records-toolkit-ui                  # start now and at every login
loginctl enable-linger $USER                                             # also start at boot, before anyone logs in
journalctl --user -u public-records-toolkit-ui -f
packaging/systemd/install.sh --user-service --uninstall
```
The installer does not enable or start anything by itself. Settings (`PRT_CASE`, `PRT_HOST`, `PRT_PORT`, `PRT_ALLOWED_HOSTS`) live in the env file it writes; restart the service after editing. The system unit runs as the user you name with a read-only system and home, writable only in the case folder.

### Using it on an existing workspace
Point `--case` at the workspace folder. The datastore is read from `<case>/datastore/case.db` and evidence from either evidence layout. Anything source-specific (loaders for your own CSV or Markdown files) stays in your private workspace and imports `datastore.store` from this repository; the toolkit holds only the generic parts. Run-time state is written to `<case>/config/connectors/` and `<case>/runs/`.

### Themes

Six themes: Light, Dark, Solarized Light, Solarized Dark, Monokai, and Neon Night (an original cyberpunk palette: near-black indigo with cyan and magenta neon and a soft glow). The picker is in the header; the choice is remembered in the browser, and the first visit follows the system light/dark setting. `?theme=<id>` overrides it for one view. About 1,300 more themes, converted from the [Gogh](https://github.com/Gogh-Co/Gogh) terminal colour schemes (MIT), are under **Settings > Themes**: search by name or author, filter dark or light, see swatches, click to use. They are listed in `ui/static/themes-gogh.json` (loaded only when that tab opens), applied as inline tokens and painted before first load from the copy kept in the browser; `tools/import_gogh_themes.py PATH/TO/gogh/data/themes.json` rebuilds the file, and `tests/test_themes.py` holds them to the same contrast rules.

| Light | Neon Night |
|---|---|
| ![Connectors page, light theme](docs/screenshots/connectors-light.png) | ![Connectors page, Neon Night theme](docs/screenshots/connectors-neon-night.png) |

Palettes live in `ui/static/themes.css` (one block per theme, identical tokens) and are listed in `themes.json`. `style.css` uses tokens only, never literal colors. `tests/test_themes.py` fails if a theme is missing a token or any text pair falls below WCAG AA contrast (4.5:1), so a new theme can be tuned by number.

## Not yet implemented

These were used by hand in a real investigation and are not yet connectors or pages here. Tables (above) holds their CSV output in the meantime.

| Area | Status |
|---|---|
| Property records (county auditor and recorder lookups) | manual; export to CSV and load as a table |
| Business registry (state filings, officers, agents) | manual; load as a table |
| Campaign finance and voter file cross-checks | manual; load as a table |
| Court dockets (state and local) | manual; findings can record case numbers |
| Meeting video transcription (download, speech-to-text, search) | scripted outside the toolkit; transcripts can be ingested as evidence |
| Board-meeting vote parsing (roll calls from minutes into board notes) | partly done by hand; a connector is planned |
| Per-state and per-county connectors | open for contributors: see [docs/coverage.md](docs/coverage.md) |

Connections is built in, not an embedded third-party mapper. The popular open-source mapping apps are separate Node or Docker applications with their own accounts and storage, which would add a second source of truth for people and evidence. Any such app can still be listed in `config/views.yaml` as an embedded view next to the built-in pages.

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
  R->>W: write EV folder (the originals only); record summary, text, hashes and custody in the database
  R->>W: add entities, facts and board notes, citing the new EV ID
  R-->>U: EV ID and fact count
```

## Scheduling connectors

Connectors do not poll by themselves. They run when you press **Run now**, when you call the runner, or, if a saved config sets a `schedule`, on that schedule. Choose **Manual**, **Daily**, **Weekly** or **Monthly** on the Connectors page, or write it in the config:

```yaml
# <case>/config/connectors/board-agendas.yaml
connector: us-boarddocs
schedule: weekly            # manual (default) | daily | weekly | monthly
inputs: {site: https://go.boarddocs.com/xx/district/Board.nsf, committee: ABC123, from: "{today-30d}", to: "{today+90d}"}
```

- **Relative dates** (`{today}`, `{today-30d}`, `{today+2w}`, `{today-1m}`; m = 30 days) are resolved at run time, so a scheduled run always asks for a current window.
- **How often is up to the source.** A connector declares `polling: {recommended: weekly, minimum: daily}` in its `connector.yaml`; a config cannot poll more often than the minimum, and nothing runs more often than daily. This keeps the toolkit a polite guest on public sites. The shipped connectors: meeting schedules daily, agendas weekly, licensure profiles monthly.
- **Restricted connectors are never scheduled.** They need a person to accept their terms each time.
- **Who triggers it.** The web server checks every 10 minutes while it is up (`PRT_SCHEDULE_CHECK_MINUTES`; start with `--no-scheduler` or `PRT_SCHEDULER=0` to turn it off), and `python3 -m runner.schedule <case folder>` does the same from cron or a systemd timer (`--dry-run` lists what is due, `--status` shows every config's last and next run). Runs are one at a time, newest results are in the run history, and a failed run is retried after 6, then 12, then 24 hours, never sooner than its next scheduled time would be.
- A scheduled run behaves exactly like a manual one: new evidence item, facts and board notes with provenance. Nothing is sent anywhere.

```mermaid
flowchart LR
  CFG["config/connectors/*.yaml<br/>schedule: daily | weekly | monthly"] --> S["runner/schedule.py<br/>what is due, back-off after failures"]
  LOG[("runs/runs.jsonl<br/>run history")] --> S
  T1["ui/scheduler.py<br/>every 10 min while the server is up"] --> S
  T2["cron or systemd timer<br/>python3 -m runner.schedule"] --> S
  S -->|due| R["runner/run.py<br/>one run at a time"]
  R --> EV[(evidence + case.db)]
  R --> LOG
```

## Try it

```bash
pip install -r requirements.txt                   # PyYAML, needed for connectors
python3 -m unittest discover -s tests -v          # run everything
cp -r examples/sample-case /tmp/case && python3 -m datastore.ingest /tmp/case
python3 -m ui.server --case /tmp/case             # web UI on every address, port 8770
python3 -m datastore.actions examples/sample-case/tracker.md --db /tmp/case/datastore/case.db   # import a Markdown tracker
python3 -m runner.run connectors/oh/educator-core --case /tmp/case \
  --input state_id=ZZ0000011 --input fixture=$PWD/connectors/oh/educator-core/fixtures/profile-ZZ0000011.json
python3 -m datastore.ingest examples/sample-case --db /tmp/sample.db
sqlite3 /tmp/sample.db "select name, count(*) from entities group by name"
```

## Guardrails in code
- `tools/check_case_data.py` blocks state-ID, SSN, phone and non-example email patterns, plus a private blocklist kept outside the repository. It runs at three points through the hooks in `.githooks/`: **pre-commit** (staged files, and the README check), **commit-msg** (the message) and **pre-push** (the messages and every file version of the commits about to be pushed, so a name committed and later removed is still caught). Turn them on once per clone with `git config core.hooksPath .githooks`. The same script runs in tests; CI cannot run the blocklist because the blocklist is private, so the hooks are the real gate.
- `datastore/store.py` never merges same-name people without an ID.
- `ui/server.py` refuses requests whose Host header is not an IP literal, localhost, this hostname or an allowed name (DNS rebinding), refuses cross-origin writes, requires JSON for writes, caps body size, and serves only files under `ui/static/`. The config API validates names and inputs and never stores secrets.
- `runner/run.py` refuses restricted connectors without `--accept-restricted`, rejects facts a connector did not declare, rejects path-traversal filenames, and writes nothing if a connector fails.
- Connectors drop SSNs and contact details before output. Only the birth year is kept, as a fact for telling same-name people apart (the full date is not imported); it is never a matching key.
- `datastore/ingest.py` verifies evidence (`verify_item`: originals against the hashes in the database; `verify_manifest`: older items against their manifest) so changed or missing files are caught.

## License
MIT. See `LICENSE`.
