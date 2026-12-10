# Contributing

## The README must always be current
The top-level `README.md` is the map of the project. Any change that adds, removes or renames a directory, module, connector, table, or data flow must update the README and its mermaid diagrams **in the same commit**. `tools/check_readme.py` (pre-commit and CI) fails when a top-level directory, a `datastore/` or `tools/` module, or a connector is not named in the README, or when the diagrams are missing. The checker catches omissions; keeping the diagrams *accurate* is on you.

## No real case data, ever
This repository is public. Use only synthetic data (`examples/`: invented names, `ZZ`-prefixed IDs, `example.org` addresses). `tools/check_case_data.py` blocks built-in patterns and a private blocklist kept outside the repo (`~/.config/public-records-workbench/blocklist.txt` or `$PRW_BLOCKLIST`). Never commit that file.

## Tests
`python3 -m unittest discover -s tests -v`
