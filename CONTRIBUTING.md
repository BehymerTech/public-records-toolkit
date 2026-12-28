# Contributing

## The README must always be current
The top-level `README.md` is the map of the project. Any change that adds, removes or renames a directory, module, connector, table, or data flow must update the README and its mermaid diagrams **in the same commit**. `tools/check_readme.py` (pre-commit and CI) fails when a top-level directory, a `datastore/` or `tools/` module, or a connector is not named in the README, or when the diagrams are missing. The checker catches omissions; keeping the diagrams *accurate* is on you.

## No real case data, ever
This repository is public. Use only synthetic data (`examples/`: invented names, `ZZ`-prefixed IDs, `example.org` addresses). `tools/check_case_data.py` blocks built-in patterns and a private blocklist kept outside the repo (`~/.config/public-records-toolkit/blocklist.txt` or `$PRT_BLOCKLIST`). Never commit that file. An allowlist excuses literal strings that would otherwise trip it: this checkout's own git remote URLs are allowed automatically, and `$PRT_ALLOWLIST` (default `~/.config/public-records-toolkit/allowlist.txt`, one string per line) can add more. Only the listed string is excused, not the rest of the line.

## Modularity
A new theme is one block in `ui/static/themes.css` plus an entry in `themes.json`; the contrast test must pass. A new page is one file in `ui/static/pages/` plus an entry in `ui/static/pages.json` and a tab in one of the sections of `ui/static/sections.json` (the menu; `tests/test_sections.py` fails if a page is left off it). A new API is one module in `ui/api/`. A new data source is one folder under `connectors/`. Do not add a framework or a build step to the UI. Buttons, forms, messages and spacing follow [UI conventions](docs/contracts/ui-conventions.md): reuse the shared classes instead of styling a page on its own.

## Tests
`python3 -m unittest discover -s tests -v`

## Adding a connector (the most useful contribution)
1. Look at [docs/coverage.md](docs/coverage.md) and open an issue ("Claim or propose a connector") so two people do not build the same one.
2. `python3 tools/new_connector.py <jurisdiction> <name> "<title>"` creates `connectors/<state>/<name>/` with a working `connector.yaml`, a `fetch.py` that reads a fixture, and a synthetic sample.
3. Replace the fixture call with the real request (standard library only, one request per second, honest User-Agent). Keep the fixture synthetic: invented names, `ZZ` IDs, `example.org` addresses.
4. Fill in `terms_note` and `polling` honestly; mark anything with use limits `restricted`.
5. Add a test (copy the Diligent test in `tests/test_runner.py`), a row in `docs/coverage.md` and a line in the README.
6. Run `python3 -m unittest discover -s tests` and open the pull request. CI runs the same tests and the README and case-data checks.

Install the safety hooks once per clone: `git config core.hooksPath .githooks`.

## Help pages and workflows
The app's Help page renders Markdown from `docs/help/` (and the README, CONTRIBUTING, CHARTER and `docs/`). A new workflow is one file plus one line in `docs/help/index.json`; see `docs/help/README.md`. A feature that changes how someone works should update the matching workflow page in the same commit.
