# Charter: Public Records Toolkit

## Purpose
A local-first toolkit for people who investigate public institutions from public records: journalists, watchdogs, researchers, and citizens. It keeps evidence, entities, records requests, and claims in one place, and keeps proven facts separate from inference.

## What it is
- An evidence store with chain of custody (one folder per item, hashed, with provenance).
- An entity and fact datastore with provenance on every fact. Collision-safe: people with the same name are never merged on a guess.
- An action tracker for records requests, outreach, and follow-ups (status: new | pending | complete).
- A board and meeting record (votes, roll calls, analyst notes).
- A claims ledger and source-tier rules that every output must respect.
- Jurisdiction connector packs (Ohio first) that fetch public records and emit evidence items and facts.
- A read-only explorer over the datastore.

## What it is not (non-goals)
- Not a threat-intel or target-profiling toolkit. No IOC enrichment, infrastructure recon, or covert collection.
- Not a people-search or doxxing tool. No aggregation of private information about private individuals.
- Not a place to publish findings. Publication decisions stay with the investigator.
- Not an automated accuser: nothing is labeled confirmed without a source and a person's sign-off.

## Intended users and use
Public-interest oversight of public bodies and public officials' official conduct: schools, boards, agencies, licensing, procurement, campaign finance.

## Guardrails (non-optional, built into the tooling)
1. **No fuzzy identity merges.** A state or official ID defines a person; name-only matches join only on an exact unique match, otherwise go to an ambiguity bucket for human review.
2. **Provenance on every fact:** source evidence ID, source tier, match basis, loaded-from.
3. **Status honesty:** automated statuses are marked `heuristic` until a person confirms them.
4. **Sensitive datasets are opt-in** (e.g. voter files): disabled by default, with the legal-use notice shown, and never used to infer anything beyond identity checks the user states.
5. **No case data in the repository.** CI fails on case names or evidence IDs; the sample case is synthetic.
6. **Nothing is sent on the user's behalf.** Drafts only.

## Reuse of upstream work
Selected pieces from assafkip/investigators-copilot (MIT) may be copied with notices kept: the evidence-item format, chain-of-custody protocol, claims-ledger and sycophancy rules, structured analysis. Nothing else is taken. The toolkit is self-contained: it does not import, call or modify the investigators-copilot repository, and it no longer writes the evidence files that repository's scripts expect (`manifest.csv`, `chain-of-custody.md`); tools that need them use the generated custody bundle. New capabilities are built here, with that repository credited as the source where something was adapted.

## Open decisions
- License (MIT, Apache-2.0, or AGPL).
- Name: settled as Public Records Toolkit.
- Whether the voter-file connector ships at all.
