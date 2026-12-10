#!/usr/bin/env python3
"""Fail if tracked, staged or new (not yet added) files, or a commit message, contain real-case data. Standard library only.

Two layers:
 1. Built-in patterns (always on): real-looking state IDs, SSNs, phone numbers, non-example email addresses.
    The synthetic sample uses ZZ-prefixed IDs and example.org addresses, which are allowed.
 2. A private blocklist (one term per line, case-insensitive, '#' comments) kept OUTSIDE the repo:
      $PRT_BLOCKLIST, else ~/.config/public-records-toolkit/blocklist.txt
    A blocklist inside a public repo would itself leak the names, so it is never committed.

usage: check_case_data.py [--staged] [--message COMMIT_MSG_FILE] [--require-blocklist]
"""
import argparse, os, re, subprocess, sys
from pathlib import Path

PATTERNS = {
    "state-id": re.compile(r"\b(?!ZZ)[A-Z]{2}\d{7}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "phone": re.compile(r"\b\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b"),
    "email": re.compile(r"\b[\w.+-]+@(?!example\.(?:org|com)\b|users\.noreply\.github\.com\b|anthropic\.com\b)[\w-]+\.[\w.-]+\b"),
}
SKIP_EXT = {".png", ".jpg", ".gif", ".pdf", ".mp4", ".wacz", ".db", ".sqlite"}

def files(staged):
    cmd = ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"] if staged else ["git", "ls-files", "--cached", "--others", "--exclude-standard"]   # tracked and not-yet-added files
    return [Path(p) for p in subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.splitlines()]

def blocklist():
    p = Path(os.environ.get("PRT_BLOCKLIST") or Path.home() / ".config" / "public-records-toolkit" / "blocklist.txt")
    if not p.exists():
        return None
    return [t.strip().lower() for t in p.read_text().splitlines() if t.strip() and not t.startswith("#")]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--message", help="check a commit message file (used by the commit-msg hook) instead of the files")
    ap.add_argument("--require-blocklist", action="store_true")
    a = ap.parse_args()
    terms = blocklist()
    if terms is None:
        print("WARNING: no private blocklist found; only built-in patterns are checked.", file=sys.stderr)
        if a.require_blocklist:
            return 2
    hits = []
    if a.message:
        text = Path(a.message).read_text(errors="replace")
        low = text.lower()
        hits += [f"commit message: contains a blocklisted term (term not shown)" for t in terms or [] if t in low]
        hits += [f"commit message: matches pattern '{n}'" for n, pat in PATTERNS.items() if pat.search(text)]
    for f in ([] if a.message else files(a.staged)):
        if f.suffix.lower() in SKIP_EXT or not f.is_file() or f.name == "LICENSE":
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        low = text.lower()
        for t in terms or []:
            if t in low:
                hits.append(f"{f}: contains a blocklisted term (term not shown)")
        for name, pat in PATTERNS.items():
            m = pat.search(text)
            if m:
                hits.append(f"{f}: matches pattern '{name}'")
    for h in dict.fromkeys(hits):
        print("BLOCK:", h)
    if hits:
        return 1
    print(f"case-data check passed ({len(terms or [])} private terms, {len(PATTERNS)} patterns)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
