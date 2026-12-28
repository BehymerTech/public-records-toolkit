-- Public Records Toolkit datastore. Standard library SQLite.
-- IDs are random UUIDs so two people with the same name stay separate entities.

CREATE TABLE IF NOT EXISTS entities (
  id              TEXT PRIMARY KEY,                       -- uuid4, generated
  type            TEXT NOT NULL CHECK (type IN ('Person','Address','Business','Social')),
  name            TEXT NOT NULL,                          -- people: normalized "First Last" (see names.py); social: "@handle (Platform)"; others as written
  raw_name        TEXT NOT NULL DEFAULT '',               -- the name exactly as the source wrote it
  name_key        TEXT NOT NULL DEFAULT '',               -- people: case/punctuation-blind match key
  description     TEXT NOT NULL DEFAULT '',
  source_evidence TEXT NOT NULL DEFAULT '',               -- EV IDs, '; '-separated (first source that created the entity, plus later ones)
  updated         TEXT                                    -- ISO date of the last change to the entity or any of its facts
);
CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(type, name);

CREATE TABLE IF NOT EXISTS facts (
  id                TEXT PRIMARY KEY,                     -- uuid4, generated
  entity_id         TEXT NOT NULL REFERENCES entities(id),
  field             TEXT NOT NULL,                        -- e.g. state_id, alias, role, court_case, pay_event, address_on_filing
  value             TEXT NOT NULL DEFAULT '',
  note              TEXT NOT NULL DEFAULT '',             -- free text detail / source label
  date              TEXT,                                 -- date the fact applies to (not the load date); for a span, its start
  date_end          TEXT,                                 -- for a span (a title held from date to date_end): the end, or 'present'
  source_evidence   TEXT NOT NULL DEFAULT '',             -- EV IDs only, '; '-separated
  source_url        TEXT NOT NULL DEFAULT '',
  tier              TEXT NOT NULL DEFAULT '',             -- T1..T4 where known
  related_entity_id TEXT REFERENCES entities(id),         -- set when the fact is a relationship (entity -> entity)
  record_ref        TEXT NOT NULL DEFAULT '',             -- groups facts that belong to one record (case no., board item, filing)
  match_basis       TEXT NOT NULL DEFAULT '',             -- how the fact was tied to the entity: state_id | name-exact | name-only-new | alias | id
  loaded_from       TEXT NOT NULL DEFAULT ''              -- the connector or import file the row came from
);
CREATE INDEX IF NOT EXISTS idx_facts_entity ON facts(entity_id, field);
CREATE INDEX IF NOT EXISTS idx_facts_field_value ON facts(field, value);
-- makes reloads idempotent
CREATE UNIQUE INDEX IF NOT EXISTS uq_facts ON facts(entity_id, field, value, IFNULL(date,''), IFNULL(related_entity_id,''), record_ref, loaded_from, note);

-- ---------------------------------------------------------------------------------------------------
-- Actions: records requests, outreach, drafts and manual follow-ups. Status is new | pending | complete.
CREATE TABLE IF NOT EXISTS actions (
  id                TEXT PRIMARY KEY,                       -- uuid4
  ref               TEXT NOT NULL,                          -- tracker number ('18b'), follow-up id ('M5'), or 'prr:<state id>'
  kind              TEXT NOT NULL CHECK (kind IN ('records_request','outreach','draft','follow_up')),
  title             TEXT NOT NULL,                          -- subject / scope (markdown allowed)
  to_entity_id      TEXT REFERENCES entities(id),           -- recipient agency or person
  subject_entity_id TEXT REFERENCES entities(id),           -- who or what the action is about, when a single one
  sent_date         TEXT,
  status            TEXT NOT NULL CHECK (status IN ('new','pending','complete','on_hold','with_agency')),
  status_text       TEXT NOT NULL DEFAULT '',               -- the original status wording
  status_basis      TEXT NOT NULL DEFAULT 'heuristic',      -- heuristic | manual (set manual once a person confirms)
  thread_ref        TEXT NOT NULL DEFAULT '',               -- Gmail thread / portal reference
  due_date          TEXT,                                   -- when a response is due or expected (see due_basis)
  due_basis         TEXT NOT NULL DEFAULT '',               -- statutory | agency-stated | requested | own
  jurisdiction      TEXT NOT NULL DEFAULT '',               -- e.g. OH, MI: which public-records law applies
  next_step         TEXT NOT NULL DEFAULT '',               -- what happens next, in a few words
  last_contact      TEXT,                                   -- date of the last message either way
  closed_date       TEXT,
  portal_ref        TEXT NOT NULL DEFAULT '',               -- agency portal reference number (GovQA, NextRequest, ...)
  source_evidence   TEXT NOT NULL DEFAULT '',               -- EV IDs of responses or related records
  updated           TEXT,
  loaded_from       TEXT NOT NULL DEFAULT '',
  ai_class          TEXT NOT NULL DEFAULT '',               -- ai | human: may an AI pass work this task first? (datastore/aiqueue.py)
  ai_class_basis    TEXT NOT NULL DEFAULT '',               -- rule | manual (a person's choice is never overwritten)
  ai_state          TEXT NOT NULL DEFAULT '',               -- '' | queued | working | done | failed
  ai_result         TEXT NOT NULL DEFAULT '',               -- the AI pass's write-up (markdown); a suggestion, never a confirmed fact
  ai_at             TEXT,
  review_state      TEXT NOT NULL DEFAULT '',               -- '' | needed | accepted | rejected: a person checks every AI result
  assignee          TEXT NOT NULL DEFAULT '',               -- username of the investigator who owns the task ('' = unassigned)
  priority          TEXT NOT NULL DEFAULT '',               -- '' (worked out from dates and flags) | critical | high | medium | low: a person's override
  parent_id         TEXT REFERENCES actions(id) ON DELETE SET NULL,  -- the task this one is tracked under (a sub-task); NULL = top level
  created           TEXT,                                   -- date the task was made (set by a trigger; older tasks: earliest date in their history)
  UNIQUE (loaded_from, ref)
);
CREATE INDEX IF NOT EXISTS idx_actions_status ON actions(status);

-- Board notes: one row per vote, recorded event, or analyst note about a board meeting or item.
CREATE TABLE IF NOT EXISTS board_notes (
  id              TEXT PRIMARY KEY,                         -- uuid4
  kind            TEXT NOT NULL CHECK (kind IN ('vote','event','note')),
  meeting_date    TEXT NOT NULL,
  meeting_type    TEXT NOT NULL DEFAULT '',                 -- Review Session | Business Meeting | Special | ...
  item_ref        TEXT NOT NULL DEFAULT '',                 -- agenda item such as '4H' or 'B3'
  title           TEXT NOT NULL DEFAULT '',
  body_md         TEXT NOT NULL DEFAULT '',                 -- motion text, event detail, or note (markdown)
  mover           TEXT NOT NULL DEFAULT '',
  seconder        TEXT NOT NULL DEFAULT '',
  result          TEXT NOT NULL DEFAULT '',
  yes_n INTEGER, no_n INTEGER, abstain_n INTEGER, absent_n INTEGER,
  ballots_json    TEXT NOT NULL DEFAULT '',                 -- {"member": "Yes|No|Abstain|Absent"} when a roll call is recorded
  entity_id       TEXT REFERENCES entities(id),             -- main person or business the item concerns, when known
  source_evidence TEXT NOT NULL DEFAULT '',
  source_url      TEXT NOT NULL DEFAULT '',
  tier            TEXT NOT NULL DEFAULT '',
  board_id        TEXT REFERENCES entities(id),             -- the board this belongs to (an entity with entity_kind=board); NULL until assigned
  event_kind      TEXT NOT NULL DEFAULT '',                 -- for events: board | supt | case | ... (the chart's marker group)
  record_ref      TEXT NOT NULL,                            -- stable key from the source (vote:123, event:e01, note:...)
  updated         TEXT,
  loaded_from     TEXT NOT NULL DEFAULT '',
  UNIQUE (loaded_from, record_ref)
);
CREATE INDEX IF NOT EXISTS idx_board_date ON board_notes(meeting_date);

-- Evidence: one row per EV item, mapped to its original files and their extracted text.
CREATE TABLE IF NOT EXISTS evidence (
  ev_id            TEXT PRIMARY KEY,                        -- 'EV-0001' (the established evidence ID, kept as the key)
  slug             TEXT NOT NULL DEFAULT '',
  title            TEXT NOT NULL DEFAULT '',
  type             TEXT NOT NULL DEFAULT '',
  tier             TEXT NOT NULL DEFAULT '',
  source_location  TEXT NOT NULL DEFAULT '',                -- URL, Drive link, email thread, or custodian
  collected        TEXT NOT NULL DEFAULT '',
  status           TEXT NOT NULL DEFAULT '',
  original_sha256  TEXT NOT NULL DEFAULT '',                -- from source.json when recorded
  content_md       TEXT NOT NULL DEFAULT '',                -- the item's content.md (markdown summary / transcription)
  folder           TEXT NOT NULL,                           -- path relative to the case folder
  updated          TEXT,
  ai_reviewed      TEXT                                     -- the date the AI pass last finished a review of the whole item (its DOC- task); NULL = never
);
CREATE TABLE IF NOT EXISTS evidence_files (
  id          TEXT PRIMARY KEY,                             -- uuid4
  ev_id       TEXT NOT NULL REFERENCES evidence(ev_id),
  path        TEXT NOT NULL,                                -- relative to the case folder
  role        TEXT NOT NULL CHECK (role IN ('original','text','content','metadata','other')),
  ext         TEXT NOT NULL DEFAULT '',
  size_bytes  INTEGER NOT NULL DEFAULT 0,
  sha256      TEXT NOT NULL DEFAULT '',
  text_of     TEXT REFERENCES evidence_files(id),           -- for a text file, the original it was extracted from
  text_md     TEXT,                                         -- file text (plain or markdown); NULL for binaries and very large files
  UNIQUE (ev_id, path)
);
CREATE INDEX IF NOT EXISTS idx_evfiles_ev ON evidence_files(ev_id, role);

-- Chain of custody: what was done to an evidence item and when (collected by a connector, text read by OCR, verified, exported). Replaces the chain-of-custody.md file for new items.
CREATE TABLE IF NOT EXISTS evidence_events (
  id      TEXT PRIMARY KEY,                                 -- uuid4
  ev_id   TEXT NOT NULL,
  at      TEXT NOT NULL,                                    -- ISO timestamp (UTC)
  action  TEXT NOT NULL,                                    -- collected | text-added | verified | exported | ...
  detail  TEXT NOT NULL DEFAULT ''                          -- JSON
);
-- How a person changed the display of a tag that comes from config/tags.yaml (name, description, colour, importance). Kept apart so syncing the file does not undo it.
CREATE TABLE IF NOT EXISTS tag_overrides (
  tag_id      TEXT PRIMARY KEY,
  label       TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  important   INTEGER NOT NULL DEFAULT 0,
  color       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_evevents_ev ON evidence_events(ev_id, at);

-- Merge log: every join of two or more people into one, with enough to undo it.
-- Two records a person (or the duplicate review) found to be different people or businesses: never offered as possible duplicates again, and a join of them is refused.
CREATE TABLE IF NOT EXISTS not_duplicates (
  a       TEXT NOT NULL,                       -- the smaller id of the pair
  b       TEXT NOT NULL,
  reason  TEXT NOT NULL DEFAULT '',
  actor   TEXT NOT NULL DEFAULT '',
  created TEXT,
  PRIMARY KEY (a, b)
);

CREATE TABLE IF NOT EXISTS merges (
  id          TEXT PRIMARY KEY,                             -- uuid4
  merged_at   TEXT NOT NULL,                                -- ISO timestamp
  kept_id     TEXT NOT NULL,
  lost_id     TEXT NOT NULL,
  lost_name   TEXT NOT NULL,
  how         TEXT NOT NULL DEFAULT '',                     -- ui | format-variant (automatic) | cli
  snapshot    TEXT NOT NULL,                                -- JSON: the lost entity row, moved fact/action/note ids, dropped duplicate fact rows
  undone_at   TEXT
);

-- What happened on an action, in order: sent, acknowledged, extension notice, fee estimate, release, denial, follow-up...
CREATE TABLE IF NOT EXISTS action_events (
  id              TEXT PRIMARY KEY,                         -- uuid4
  action_id       TEXT NOT NULL REFERENCES actions(id),
  event_date      TEXT NOT NULL,
  kind            TEXT NOT NULL,                            -- see datastore/lifecycle.py EVENT_KINDS
  summary         TEXT NOT NULL DEFAULT '',
  source_evidence TEXT NOT NULL DEFAULT '',                 -- EV ids of the letter, release or screenshot
  message_ref     TEXT NOT NULL DEFAULT '',                 -- email message or portal entry
  actor           TEXT NOT NULL DEFAULT '',                 -- username of the person (or ai) who made the entry
  created         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_action_events ON action_events(action_id, event_date);

-- Findings: one row per finding about a person or organization (an issue, its category and status, and where it came from).
CREATE TABLE IF NOT EXISTS findings (
  id              TEXT PRIMARY KEY,                         -- uuid4
  entity_id       TEXT REFERENCES entities(id),
  category        TEXT NOT NULL DEFAULT '',                 -- e.g. pending, discipline, note
  status          TEXT NOT NULL DEFAULT '',                 -- e.g. pending, recent, resolved
  role            TEXT NOT NULL DEFAULT '',
  issue           TEXT NOT NULL DEFAULT '',
  detail          TEXT NOT NULL DEFAULT '',
  notified        TEXT NOT NULL DEFAULT '',                 -- who has been told, free text
  source_evidence TEXT NOT NULL DEFAULT '',
  tier            TEXT NOT NULL DEFAULT '',
  record_ref      TEXT NOT NULL,
  updated         TEXT,
  loaded_from     TEXT NOT NULL DEFAULT '',
  UNIQUE (loaded_from, record_ref)
);
CREATE INDEX IF NOT EXISTS idx_findings_entity ON findings(entity_id);

-- Claims: statements the work relies on, with how each is known. A claim cannot be 'supported' without a basis and evidence.
CREATE TABLE IF NOT EXISTS claims (
  id                TEXT PRIMARY KEY,                       -- uuid4
  ref               TEXT NOT NULL,                          -- C-0001 for claims made here; the ledger's claim_id for imported ones
  claim             TEXT NOT NULL,
  status            TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','supported','disputed','retracted')),
  confidence        TEXT NOT NULL DEFAULT 'unrated' CHECK (confidence IN ('unrated','low','medium','high')),
  tier              TEXT NOT NULL DEFAULT '',
  subject_entity_id TEXT REFERENCES entities(id),
  source_evidence   TEXT NOT NULL DEFAULT '',
  basis             TEXT NOT NULL DEFAULT '',               -- how it is known: the document, the command that was run
  result            TEXT NOT NULL DEFAULT '',               -- what that produced
  derived_from      TEXT NOT NULL DEFAULT '',               -- refs of claims this one rests on, '; '-separated
  created           TEXT,
  updated           TEXT,
  loaded_from       TEXT NOT NULL DEFAULT '',
  UNIQUE (loaded_from, ref)
);
CREATE INDEX IF NOT EXISTS idx_claims_status ON claims(status);

-- Finding lifecycle: every status change made from the Findings page (one row per finding per change). A status set by hand is kept when the source file is reloaded.
CREATE TABLE IF NOT EXISTS finding_history (
  id          TEXT PRIMARY KEY,
  finding_id  TEXT NOT NULL,
  changed_at  TEXT NOT NULL,
  old_status  TEXT NOT NULL DEFAULT '',
  new_status  TEXT NOT NULL DEFAULT '',
  how         TEXT NOT NULL DEFAULT ''                  -- ui | bulk
);
CREATE INDEX IF NOT EXISTS idx_finding_history ON finding_history(finding_id, changed_at);

-- Which findings a claim rests on (many to many). Both sides keep their ids across reloads, so the link survives.
CREATE TABLE IF NOT EXISTS claim_findings (
  claim_id   TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  finding_id TEXT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
  created    TEXT,
  PRIMARY KEY (claim_id, finding_id)
);
CREATE INDEX IF NOT EXISTS idx_claim_findings_finding ON claim_findings(finding_id);

-- Data tables: CSV files loaded as-is into their own tables (t_<name>) so they can be browsed and searched. Every column is text.
CREATE TABLE IF NOT EXISTS data_tables (
  name         TEXT PRIMARY KEY,                            -- table name without the t_ prefix
  title        TEXT NOT NULL DEFAULT '',
  description  TEXT NOT NULL DEFAULT '',
  source_path  TEXT NOT NULL,                               -- relative to the case folder
  rows         INTEGER NOT NULL DEFAULT 0,
  columns_json TEXT NOT NULL,                               -- [{"name": sql column, "label": header as written, "numeric": bool}]
  loaded_at    TEXT NOT NULL
);

-- Links: relationships a person records between two entities (employer, relative, associate, same address...), with how well each is documented.
-- status is the weight: confirmed (public record or primary document) 3, self_reported (the subject's own résumé or posts) 2, unverified (one secondary source) 1,
-- rumored (hearsay: someone's account of what others say or have seen, no record) 0.5.
CREATE TABLE IF NOT EXISTS links (
  id              TEXT PRIMARY KEY,                         -- uuid4
  a_entity_id     TEXT NOT NULL REFERENCES entities(id),
  b_entity_id     TEXT NOT NULL REFERENCES entities(id),
  kind            TEXT NOT NULL DEFAULT 'associated',       -- short label shown on the line: "Band teacher, hired 2022"
  status          TEXT NOT NULL DEFAULT 'unverified' CHECK (status IN ('confirmed','self_reported','unverified','rumored')),
  basis           TEXT NOT NULL DEFAULT '',                 -- what supports it: the document, the quote, the reasoning
  urls            TEXT NOT NULL DEFAULT '',                 -- source pages, one per line (http or https)
  note            TEXT NOT NULL DEFAULT '',
  source_evidence TEXT NOT NULL DEFAULT '',
  created         TEXT,
  CHECK (a_entity_id != b_entity_id)
);
CREATE INDEX IF NOT EXISTS idx_links_a ON links(a_entity_id);
CREATE INDEX IF NOT EXISTS idx_links_b ON links(b_entity_id);
-- Looking up the link between two given records (employment.refresh does this thousands of times): without it SQLite searches by the organization,
-- which for a large employer means thousands of rows each time, and the refresh held the write lock for 20+ seconds.
CREATE INDEX IF NOT EXISTS idx_links_ab ON links(a_entity_id, b_entity_id);

-- Documents: the case's own reports, profiles and visualizations (markdown, HTML, PDF, images) catalogued so they can be listed, searched and opened.
CREATE TABLE IF NOT EXISTS documents (
  id          TEXT PRIMARY KEY,                             -- uuid4
  path        TEXT NOT NULL UNIQUE,                         -- relative to the case folder
  title       TEXT NOT NULL,
  grp         TEXT NOT NULL DEFAULT '',                     -- group name from config/documents.yaml (e.g. Reports, Profiles)
  kind        TEXT NOT NULL,                                -- md | html | pdf | image | text | other
  size_bytes  INTEGER NOT NULL DEFAULT 0,
  modified    TEXT,
  text        TEXT,                                         -- searchable text (markdown and text as-is, HTML with tags removed)
  loaded_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_grp ON documents(grp);

-- Other names a person is known by. Recorded when people are joined (the names that did not match exactly) or by hand. Matching on
-- load uses alias_key too, so loading the old spelling again lands on the joined person instead of recreating the duplicate.
CREATE TABLE IF NOT EXISTS entity_aliases (
  id         TEXT PRIMARY KEY,                              -- uuid4
  entity_id  TEXT NOT NULL REFERENCES entities(id),
  alias      TEXT NOT NULL,                                 -- as written
  alias_key  TEXT NOT NULL,                                 -- normalized like entities.name_key
  source     TEXT NOT NULL DEFAULT 'manual',                -- merge | manual
  source_ref TEXT NOT NULL DEFAULT '',                      -- the merges.id for source 'merge'
  note       TEXT NOT NULL DEFAULT '',
  created    TEXT,
  UNIQUE (entity_id, alias)
);
CREATE INDEX IF NOT EXISTS idx_aliases_key ON entity_aliases(alias_key);

-- Comments: free-text notes attached to any record by type and id (kept apart from the records so they survive reloads and rebuilds).
CREATE TABLE IF NOT EXISTS comments (
  id          TEXT PRIMARY KEY,                             -- uuid4
  target_type TEXT NOT NULL,                                -- entity | action | finding | claim | evidence | document | board_note | link
  target_id   TEXT NOT NULL,                                -- id of that record (EV-0001 for evidence)
  body        TEXT NOT NULL,
  author      TEXT NOT NULL DEFAULT '',                  -- the username who wrote it (ai for the AI pass)
  created     TEXT NOT NULL,
  updated     TEXT,
  kind        TEXT NOT NULL DEFAULT 'human',             -- human | ai: an accepted AI result is kept as an ai comment, so the history reads in order
  image_path  TEXT NOT NULL DEFAULT '',                  -- an image comment: the file, inside the case folder (comments/images/<hash>.<ext>); see commentimg.py
  image_mime  TEXT NOT NULL DEFAULT '',
  image_alt   TEXT NOT NULL DEFAULT '',                  -- the image's text, read by OCR (or corrected by hand): its alt text, and searchable
  image_ocr   TEXT NOT NULL DEFAULT ''                   -- read by OCR | no text found | no OCR tool | corrected by hand
);
CREATE INDEX IF NOT EXISTS idx_comments_target ON comments(target_type, target_id);

-- Groups: which cluster(s) of the connection map an entity belongs to (rank 0 is its main group; others are shown as also belonging there).
CREATE TABLE IF NOT EXISTS entity_groups (
  entity_id TEXT NOT NULL REFERENCES entities(id),
  grp       TEXT NOT NULL,
  rank      INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (entity_id, grp)
);
CREATE INDEX IF NOT EXISTS idx_groups_grp ON entity_groups(grp);

-- Hand edits to entities and facts: what changed, so cleanup is traceable. Detail is JSON with before and after.
CREATE TABLE IF NOT EXISTS entity_edits (
  id        TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL,                               -- not a foreign key: the log outlives a deleted entity
  at        TEXT NOT NULL,
  action    TEXT NOT NULL,                               -- rename | describe | retype | add_fact | edit_fact | delete_fact | delete_entity | social
  detail    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_entity_edits_entity ON entity_edits(entity_id, at);

-- A fact the user corrected or deleted by hand. Loading the same source again would add the original back; this stops it.
CREATE TABLE IF NOT EXISTS fact_tombstones (
  entity_id   TEXT NOT NULL,
  field       TEXT NOT NULL,
  value       TEXT NOT NULL,
  date        TEXT NOT NULL DEFAULT '',
  related     TEXT NOT NULL DEFAULT '',
  record_ref  TEXT NOT NULL DEFAULT '',
  loaded_from TEXT NOT NULL DEFAULT '',
  note        TEXT NOT NULL DEFAULT '',
  created     TEXT,
  PRIMARY KEY (entity_id, field, value, date, related, record_ref, loaded_from, note)
);

-- Tags: short labels on entities, used as quick filters and callouts. A tag is defined once (tag_defs) and applied to many entities.
-- source on tag_defs: config (from config/tags.yaml, rules re-applied after each run), manual (made in the UI, applied by hand).
-- source on entity_tags: rule (computed, recomputed on apply), manual (put there by a person), suppressed (a person removed a rule tag; rules do not re-add it).
CREATE TABLE IF NOT EXISTS tag_defs (
  id          TEXT PRIMARY KEY,                         -- slug: lowercase letters, digits, hyphens
  label       TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  important   INTEGER NOT NULL DEFAULT 0,               -- shown as a callout on the entity page and list
  color       TEXT NOT NULL DEFAULT '',                 -- a theme token name: accent, good, warn, bad, info (never a raw color)
  source      TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('config','manual')),
  rule_json   TEXT NOT NULL DEFAULT '',
  position    INTEGER NOT NULL DEFAULT 0,
  created     TEXT
);
CREATE TABLE IF NOT EXISTS entity_tags (
  entity_id TEXT NOT NULL REFERENCES entities(id),
  tag_id    TEXT NOT NULL REFERENCES tag_defs(id),
  source    TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('rule','manual','suppressed')),
  basis     TEXT NOT NULL DEFAULT '',                   -- why: the rule's text, or what the person wrote
  created   TEXT,
  PRIMARY KEY (entity_id, tag_id)
);
CREATE INDEX IF NOT EXISTS idx_entity_tags_tag ON entity_tags(tag_id, source);

-- Photos attached to an entity. The file lives inside the case folder (photos/); this row says whose it is, where it came from and which is the main one.
CREATE TABLE IF NOT EXISTS entity_photos (
  id         TEXT PRIMARY KEY,
  entity_id  TEXT NOT NULL REFERENCES entities(id),
  path       TEXT NOT NULL,                              -- relative to the case folder
  mime       TEXT NOT NULL,
  sha256     TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  caption    TEXT NOT NULL DEFAULT '',
  source     TEXT NOT NULL DEFAULT '',                   -- where the photo came from (a page, an evidence id, who supplied it)
  is_primary INTEGER NOT NULL DEFAULT 0,
  added      TEXT
);
CREATE INDEX IF NOT EXISTS idx_entity_photos_entity ON entity_photos(entity_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_entity_photos_hash ON entity_photos(entity_id, sha256);

-- Periods of office shown as bands behind the vote charts (a president's term, say).
CREATE TABLE IF NOT EXISTS board_bands (
  id       TEXT PRIMARY KEY,
  board_id TEXT NOT NULL REFERENCES entities(id),
  label    TEXT NOT NULL,                                 -- short name shown on the band
  role     TEXT NOT NULL DEFAULT '',
  start    TEXT NOT NULL,
  end      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_board_bands_board ON board_bands(board_id, start);

-- Saved filters on the Triage list: a named set of filter choices, kept per person.
CREATE TABLE IF NOT EXISTS saved_filters (
  id      TEXT PRIMARY KEY,
  owner   TEXT NOT NULL DEFAULT '',
  page    TEXT NOT NULL,
  name    TEXT NOT NULL,
  params  TEXT NOT NULL DEFAULT '{}',
  created TEXT NOT NULL,
  UNIQUE (owner, page, name)
);

-- Changes the AI pass proposed while working a Triage task: a fact or a link, each with the exact quote from an evidence item that supports it.
-- A high-confidence change whose quote checks out against the evidence text is applied at once (and can be undone); everything else waits for a person.
CREATE TABLE IF NOT EXISTS ai_enrichments (
  id          TEXT PRIMARY KEY,
  action_id   TEXT NOT NULL REFERENCES actions(id),
  kind        TEXT NOT NULL CHECK (kind IN ('fact','link','finding')),
  payload     TEXT NOT NULL,                                -- JSON: what to record (entity ids resolved)
  summary     TEXT NOT NULL DEFAULT '',                     -- one readable line
  confidence  TEXT NOT NULL DEFAULT 'low',                  -- high | medium | low, as the AI stated it
  evidence    TEXT NOT NULL DEFAULT '',
  quote       TEXT NOT NULL DEFAULT '',
  status      TEXT NOT NULL CHECK (status IN ('applied','proposed','dismissed','undone')),
  reason      TEXT NOT NULL DEFAULT '',                     -- why it was not applied automatically, or what happened
  applied_id  TEXT NOT NULL DEFAULT '',                     -- id of the fact or link it created
  created     TEXT NOT NULL,
  decided_by  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_enrichments_action ON ai_enrichments(action_id);

-- The address enrichment workflow (datastore/addrflow.py): one row per Address, updated each time the workflow runs on it.
CREATE TABLE IF NOT EXISTS address_workflow (
  entity_id  TEXT PRIMARY KEY REFERENCES entities(id),
  status     TEXT NOT NULL DEFAULT '',                      -- no-county | no-source | no-match | no-connection | proposed | error
  county     TEXT NOT NULL DEFAULT '',
  source_id  TEXT NOT NULL DEFAULT '',
  steps      TEXT NOT NULL DEFAULT '[]',                    -- JSON list of {step, ok, detail}
  ev_id      TEXT NOT NULL DEFAULT '',                      -- the evidence item holding what the county source said
  action_id  TEXT NOT NULL DEFAULT '',                      -- the Triage task asking for review
  manual     INTEGER NOT NULL DEFAULT 0,                    -- 1 when a person ran it from the address page
  ran        TEXT NOT NULL DEFAULT ''
);

-- Every attempt of the web capture workflow (datastore/capture.py). status: filed | unchanged | duplicate | queued | rejected | failed. text_sha fingerprints the page's visible text.
CREATE TABLE IF NOT EXISTS web_captures (
  id        TEXT PRIMARY KEY,
  url       TEXT NOT NULL,                                 -- as requested
  final_url TEXT NOT NULL DEFAULT '',                      -- after redirects
  entity_id TEXT NOT NULL DEFAULT '',                      -- the person, business or account it was started from ('' for none)
  ev_id     TEXT NOT NULL DEFAULT '',
  status    TEXT NOT NULL,
  warning   TEXT NOT NULL DEFAULT '',
  note      TEXT NOT NULL DEFAULT '',
  text_sha  TEXT NOT NULL DEFAULT '',
  captured  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_captures_url ON web_captures(url);
CREATE INDEX IF NOT EXISTS idx_web_captures_entity ON web_captures(entity_id);

-- Links set aside because an identical one (same two records, same label) was kept (datastore/links_tidy.py). The full row is kept so it can be restored.
CREATE TABLE IF NOT EXISTS removed_links (
  id         TEXT PRIMARY KEY,                              -- the link's own id
  kept_id    TEXT NOT NULL DEFAULT '',                      -- the link that was kept in its place
  row        TEXT NOT NULL,                                 -- JSON of the whole links row
  reason     TEXT NOT NULL DEFAULT '',
  removed    TEXT NOT NULL
);

-- What each full capture of a login-protected page held (datastore/social.py), so the next capture can tell what is new. kind: follower | following | friend | post.
CREATE TABLE IF NOT EXISTS social_items (
  page_key      TEXT NOT NULL,                              -- social.key(url)
  kind          TEXT NOT NULL,
  item_key      TEXT NOT NULL,                              -- hash of the handle (or name), or of the post id / address / text
  label         TEXT NOT NULL DEFAULT '',
  first_seen    TEXT NOT NULL,
  last_seen     TEXT NOT NULL,
  first_capture TEXT NOT NULL DEFAULT '',
  last_capture  TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (page_key, kind, item_key)
);

-- Staff sweeps (datastore/sweeps.py): a list of people (a staff directory, a board's roster, a list of coaches) checked one by one against a licensing source.
-- The people, how each was identified and what the check found live here, not in CSV files; Workflows > Sweeps shows them and exports a CSV when one is wanted.
CREATE TABLE IF NOT EXISTS sweeps (
  id             TEXT PRIMARY KEY,                          -- uuid4
  name           TEXT NOT NULL UNIQUE,                      -- short id, lower-case: 'nurses-2026'
  title          TEXT NOT NULL DEFAULT '',
  description    TEXT NOT NULL DEFAULT '',
  title_filter   TEXT NOT NULL DEFAULT '',                  -- regular expression: only roster rows whose job title matches are added ('' = all)
  exclude_filter TEXT NOT NULL DEFAULT '',                  -- regular expression: roster rows whose job title matches are left out
  source         TEXT NOT NULL DEFAULT 'oh-educator-core',  -- the licensing source looked up
  action_id      TEXT REFERENCES actions(id) ON DELETE SET NULL,   -- the sweep's Triage task; changes found later are sub-tasks of it
  created        TEXT NOT NULL,
  updated        TEXT,
  checked        TEXT                                       -- when the last check finished
);
CREATE TABLE IF NOT EXISTS sweep_members (
  id            TEXT PRIMARY KEY,                           -- uuid4
  sweep_id      TEXT NOT NULL REFERENCES sweeps(id) ON DELETE CASCADE,
  last          TEXT NOT NULL,
  first         TEXT NOT NULL DEFAULT '',
  title         TEXT NOT NULL DEFAULT '',                   -- job title as the roster gives it
  location      TEXT NOT NULL DEFAULT '',
  roster_name   TEXT NOT NULL DEFAULT '',                   -- the name exactly as the roster wrote it, when a name variant changed it
  entity_id     TEXT REFERENCES entities(id) ON DELETE SET NULL,
  state_id      TEXT NOT NULL DEFAULT '',
  match         TEXT NOT NULL DEFAULT 'pending' CHECK (match IN ('pending','matched','ambiguous','no_record','excluded')),
  match_basis   TEXT NOT NULL DEFAULT '',                   -- how the identity was settled: 'one exact name match', 'state ID printed in EV-0012', 'set by jdoe'
  match_manual  INTEGER NOT NULL DEFAULT 0,                 -- 1 = a person settled it; automatic steps never change it
  candidates    TEXT NOT NULL DEFAULT '',                   -- JSON list of {state_id, name, birth_year} when ambiguous
  flag          TEXT NOT NULL DEFAULT '',                   -- '' (not assessed) | ok | discipline | no_role_credential | license_gap | credential_action | several, comma separated
  flag_detail   TEXT NOT NULL DEFAULT '',
  summary       TEXT NOT NULL DEFAULT '',                   -- current credentials in a line
  review_status TEXT NOT NULL DEFAULT '',                   -- a person's verdict: '' | open | cleared | concern | historical
  review_note   TEXT NOT NULL DEFAULT '',
  extra         TEXT NOT NULL DEFAULT '',                   -- JSON: other roster columns kept as written
  checked       TEXT,
  updated       TEXT,
  UNIQUE (sweep_id, last, first, title, location)
);
CREATE INDEX IF NOT EXISTS idx_sweep_members_sweep ON sweep_members(sweep_id, match);
CREATE INDEX IF NOT EXISTS idx_sweep_members_entity ON sweep_members(entity_id);
-- What happened to each person in a sweep: identified (and from what), flag changed, a person's review. Replaces the identity-resolution CSV logs.
CREATE TABLE IF NOT EXISTS sweep_events (
  id         INTEGER PRIMARY KEY,
  sweep_id   TEXT NOT NULL REFERENCES sweeps(id) ON DELETE CASCADE,
  member_id  TEXT REFERENCES sweep_members(id) ON DELETE CASCADE,
  at         TEXT NOT NULL,
  kind       TEXT NOT NULL,                                 -- added | identified | ambiguous | no_record | flag | review | note
  text       TEXT NOT NULL DEFAULT '',
  actor      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sweep_events_member ON sweep_events(member_id);
-- Other ways a list writes a person's name ('Quillon-Ashdown' for 'Ashdown-Quillon'): applied to roster rows before they are matched.
CREATE TABLE IF NOT EXISTS name_variants (
  alias      TEXT PRIMARY KEY COLLATE NOCASE,               -- 'Last, First' as a list writes it
  canonical  TEXT NOT NULL,                                 -- 'Last, First' as the person's record has it
  note       TEXT NOT NULL DEFAULT '',
  created    TEXT NOT NULL
);
-- Which credential a job title normally needs: a person in a sweep whose title matches title_pattern and who holds no current credential matching
-- credential_pattern is flagged no_role_credential. Both are regular expressions, case ignored. Editable on Workflows > Sweeps.
CREATE TABLE IF NOT EXISTS role_rules (
  id                 INTEGER PRIMARY KEY,
  title_pattern      TEXT NOT NULL,
  credential_pattern TEXT NOT NULL,
  note               TEXT NOT NULL DEFAULT ''
);

-- Case rules (datastore/caserules.py): the investigator's standing handling rules for particular records, kept with the case and enforced when anything
-- leaves it (a share bundle, a packet). internal_only: never leaves the case. counsel_first / ask_first: leaves only with a person's recorded sign-off.
-- rumor: may leave, labelled as a rumor every time. withhold_term: these words are replaced with [withheld] in anything that leaves; an original file
-- whose text holds them is held back. withhold_field: facts of this field never leave (target_id is the field name, e.g. birth_date).
CREATE TABLE IF NOT EXISTS case_rules (
  id           TEXT PRIMARY KEY,                            -- uuid4
  kind         TEXT NOT NULL CHECK (kind IN ('internal_only','counsel_first','ask_first','rumor','withhold_term','withhold_field','reference_only')),
  target_type  TEXT NOT NULL CHECK (target_type IN ('entity','evidence','link','finding','table','term','field')),
  target_id    TEXT NOT NULL,                               -- entity or link id, EV id, finding id, table name, the words, or the fact field
  label        TEXT NOT NULL DEFAULT '',                    -- shown wherever the record is shown: 'possibly sealed', 'rumor: unconfirmed'
  note         TEXT NOT NULL DEFAULT '',                    -- why, and who decided
  active       INTEGER NOT NULL DEFAULT 1,
  created      TEXT NOT NULL,
  updated      TEXT,
  actor        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_case_rules_target ON case_rules(target_type, target_id);
-- What happened to each rule: made, changed, turned off, and every sign-off given to let a record leave the case.
CREATE TABLE IF NOT EXISTS case_rule_log (
  id       INTEGER PRIMARY KEY,
  rule_id  TEXT NOT NULL,
  at       TEXT NOT NULL,
  what     TEXT NOT NULL,                                   -- created | changed | off | on | signed_off
  detail   TEXT NOT NULL DEFAULT '',
  actor    TEXT NOT NULL DEFAULT ''
);

-- Board watch: public meeting portals (BoardDocs, Diligent Community) checked for new or amended meetings. Each new meeting's agenda and the
-- files it links to are filed as evidence by the portal's connector; the case's saved name searches (watch_terms) are run over their text, and
-- every mention found goes to Triage under the watch's task (WATCH-<name>). See datastore/boardwatch.py.
CREATE TABLE IF NOT EXISTS board_watches (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,                          -- short name: letters, digits, hyphens
  title       TEXT NOT NULL DEFAULT '',
  platform    TEXT NOT NULL CHECK (platform IN ('boarddocs','diligent')),
  site        TEXT NOT NULL,                                 -- BoardDocs site (…/Board.nsf) or Diligent portal root
  committee   TEXT NOT NULL DEFAULT '',                      -- BoardDocs committee id
  start       TEXT NOT NULL,                                 -- the first meeting date read
  action_id   TEXT,                                          -- its Triage task
  created     TEXT NOT NULL,
  updated     TEXT NOT NULL,
  checked     TEXT NOT NULL DEFAULT '',
  last_result TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS board_watch_meetings (
  watch_id     TEXT NOT NULL REFERENCES board_watches(id) ON DELETE CASCADE,
  meeting_key  TEXT NOT NULL,                                -- the portal's meeting id
  meeting_date TEXT NOT NULL DEFAULT '',
  title        TEXT NOT NULL DEFAULT '',
  fingerprint  TEXT NOT NULL DEFAULT '',                     -- agenda words and file list: a change means the agenda was amended
  ev_ids       TEXT NOT NULL DEFAULT '',                     -- every evidence item filed for it, '; '-separated (one per version)
  files        INTEGER NOT NULL DEFAULT 0,
  hits         INTEGER NOT NULL DEFAULT 0,
  checked      TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (watch_id, meeting_key)
);
-- The case's saved name searches, run on every watched meeting. kind name: 'First Last' or 'Last, First' (both orders, middle names and
-- initials, a hyphen or a space in a double surname, and the name variants recorded on Workflows > Sweeps); kind words: the words as written.
CREATE TABLE IF NOT EXISTS watch_terms (
  id       TEXT PRIMARY KEY,
  term     TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind     TEXT NOT NULL DEFAULT 'name' CHECK (kind IN ('name','words')),
  note     TEXT NOT NULL DEFAULT '',
  active   INTEGER NOT NULL DEFAULT 1,
  created  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS board_watch_hits (
  id          TEXT PRIMARY KEY,
  watch_id    TEXT NOT NULL REFERENCES board_watches(id) ON DELETE CASCADE,
  meeting_key TEXT NOT NULL,
  term        TEXT NOT NULL,
  ev_id       TEXT NOT NULL,
  file        TEXT NOT NULL,                                 -- the file's name in the evidence item
  page        INTEGER NOT NULL DEFAULT 1,
  excerpt     TEXT NOT NULL,                                 -- the line, withheld words blanked (case rules)
  url         TEXT NOT NULL DEFAULT '',
  action_id   TEXT,                                          -- the Triage sub-task that reported it
  created     TEXT NOT NULL,
  UNIQUE (watch_id, meeting_key, term, file, page, excerpt)
);
CREATE INDEX IF NOT EXISTS idx_board_watch_hits ON board_watch_hits(watch_id, meeting_key);

-- The case synopsis (datastore/synopsis.py): the investigator's own summary, targets and scope. Every saved version is kept; the last row is the current one.
CREATE TABLE IF NOT EXISTS case_synopsis (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  body    TEXT NOT NULL,                                     -- Markdown
  author  TEXT NOT NULL DEFAULT '',
  at      TEXT NOT NULL
);

-- Every change a person made to a claim: what the fields said before and after.
CREATE TABLE IF NOT EXISTS claim_history (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id    TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  changed_at  TEXT NOT NULL,
  actor       TEXT NOT NULL DEFAULT '',
  changes     TEXT NOT NULL                                   -- JSON: {field: [before, after]}; the entity is written by name
);
CREATE INDEX IF NOT EXISTS idx_claim_history ON claim_history(claim_id, id);
