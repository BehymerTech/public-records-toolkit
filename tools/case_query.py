#!/usr/bin/env python3
"""Read-only questions about a case, for the AI pass (and for anyone at a terminal). Standard library only. Prints JSON.

    case_query.py <case> search "<words>" [--limit N]       evidence text (full-text index), record names and aliases, and fact values that match
    case_query.py <case> entity "<name or id>"              everything the case holds on one record: aliases, tags, facts, connections, findings, claims,
                                                            case rules, open tasks and the evidence that cites it (several matches: the candidates)
    case_query.py <case> find "<query>" [--limit N]         records by the entity query language (type:Person tag:dps-board role:teacher ...; see datastore/query.py)
    case_query.py <case> evidence EV-nnnn [--offset N] [--limit N]   an item's title, source, summary, AI review date and its text, a page at a time
    case_query.py <case> path "<name or id>" "<name or id>" [--depth N]   the shortest chains of recorded connections between two records (default depth 3)
    case_query.py <case> rules                              the case's handling rules (internal only, rumor, withheld words, ...)

The database is opened read-only: nothing here can change the case. Full dates of birth are left out (birth years are given); words the case withholds are shown as [withheld]."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datastore.casequery import connect, entity, evidence, find, path, rules, scrub, search, withheld   # noqa: E402

def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    case, cmd, rest = argv[0], argv[1], argv[2:]
    opt = lambda k, d: int(rest[rest.index(k) + 1]) if k in rest else d
    args = [x for i, x in enumerate(rest) if not x.startswith("--") and (i == 0 or not rest[i - 1].startswith("--"))]
    con = connect(case)
    terms = withheld(con)
    if cmd == "search" and args:
        out = search(con, args[0], opt("--limit", 30))
    elif cmd == "entity" and args:
        out = entity(con, args[0])
    elif cmd == "find" and args:
        out = find(con, args[0], opt("--limit", 60))
    elif cmd == "evidence" and args:
        out = evidence(con, args[0], opt("--offset", 0), opt("--limit", 40000))
    elif cmd == "path" and len(args) >= 2:
        out = path(con, args[0], args[1], opt("--depth", 3))
    elif cmd == "rules":
        out = rules(con)
    else:
        raise SystemExit(__doc__)
    print(json.dumps(scrub(out, terms), indent=1, ensure_ascii=False, default=str))

if __name__ == "__main__":
    main(sys.argv[1:])
