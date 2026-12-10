#!/usr/bin/env python3
"""Fail if tracked, staged or new (not yet added) files, or a commit message, contain real-case data. Standard library only.

Two layers:
 1. Built-in patterns (always on): real-looking state IDs, SSNs, phone numbers, non-example email addresses.
    The synthetic sample uses ZZ-prefixed IDs and example.org addresses, which are allowed.
 2. A private blocklist (one term per line, case-insensitive, '#' comments) kept OUTSIDE the repo:
      $PRT_BLOCKLIST, else ~/.config/public-records-toolkit/blocklist.txt
    A blocklist inside a public repo would itself leak the names, so it is never committed.

 3. An allowlist of literal strings that are fine even though they contain a blocked term or look like an email address: this
    checkout's own git remote URLs (https and ssh forms, read from `git remote`), plus any lines in
      $PRT_ALLOWLIST, else ~/.config/public-records-toolkit/allowlist.txt
    The allowed strings are removed from the text before it is checked; nothing else in the same line is excused.

usage: check_case_data.py [--staged] [--message COMMIT_MSG_FILE] [--history [RANGE|all]] [--require-blocklist]
--history checks the messages and every file version of commits about to be pushed (pre-push hook), so a name committed and
then removed is still caught before it reaches the public remote.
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

def allowlist():
    """Literal strings to ignore: this checkout's git remote URLs in every form, plus the private allowlist file."""
    out = set()
    p = Path(os.environ.get("PRT_ALLOWLIST") or Path.home() / ".config" / "public-records-toolkit" / "allowlist.txt")
    if p.exists():
        out |= {t.strip() for t in p.read_text().splitlines() if t.strip() and not t.startswith("#")}
    try:
        urls = subprocess.run(["git", "remote", "-v"], capture_output=True, text=True).stdout.split()
    except OSError:
        urls = []
    for u in urls:
        if "://" in u or re.match(r"^[\w.-]+@[\w.-]+:", u):
            base = u[:-4] if u.endswith(".git") else u
            m = re.match(r"^(?:ssh://)?(?:[\w.-]+@)?([\w.-]+)[:/](.+)$", base.replace("https://", "").replace("http://", "")) if "@" in base or "://" in base else None
            out |= {u, base, base + ".git"}
            if m and m.group(1) and "/" in m.group(2) and "@" not in u.split("://")[-1].split("/")[0].replace("git@", ""):
                host, path = m.group(1), m.group(2)
                out |= {f"https://{host}/{path}", f"https://{host}/{path}.git", f"git@{host}:{path}", f"git@{host}:{path}.git", f"{host}/{path}"}
    return sorted((x for x in out if len(x) > 8), key=len, reverse=True)           # longest first so a short form never hides part of a long one

def scrub(text, allowed):
    for a in allowed:
        text = re.sub(re.escape(a), " ", text, flags=re.I)
    return text

def history_hits(rng, terms, allowed=()):
    """Hits in commit messages and in every file version introduced by the commits in a range."""
    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True, errors="replace").stdout
    if rng == "all":
        revs = ["--all"]
    elif rng == "unpushed":
        up = subprocess.run(["git", "rev-parse", "--verify", "-q", "@{u}"], capture_output=True, text=True).stdout.strip()
        revs = [f"{up}..HEAD"] if up else ["HEAD"]
    else:
        revs = [rng]
    out = []
    for c in git("rev-list", *revs).split():
        short = c[:8]
        msg = scrub(git("show", "-s", "--format=%B", c), allowed)
        if any(t in msg.lower() for t in terms) or any(p.search(msg) for p in PATTERNS.values()):
            out.append(f"commit {short}: message contains a blocklisted term or matches a pattern")
        for line in git("show", "--format=", "--name-only", c).splitlines():
            if Path(line).suffix.lower() in SKIP_EXT or Path(line).name == "LICENSE":
                continue
            text = scrub(git("show", f"{c}:{line}"), allowed)
            low = text.lower()
            if any(t in low for t in terms):
                out.append(f"commit {short}: {line} contains a blocklisted term (term not shown)")
            for name, pat in PATTERNS.items():
                if pat.search(text):
                    out.append(f"commit {short}: {line} matches pattern '{name}'")
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--message", help="check a commit message file (used by the commit-msg hook) instead of the files")
    ap.add_argument("--history", nargs="?", const="unpushed", metavar="RANGE",
                    help="scan commit messages and every file version in a revision range (default: commits not yet on the remote; 'all' for everything). Used by the pre-push hook")
    ap.add_argument("--require-blocklist", action="store_true")
    a = ap.parse_args()
    terms = blocklist()
    if terms is None:
        print("WARNING: no private blocklist found; only built-in patterns are checked.", file=sys.stderr)
        if a.require_blocklist:
            return 2
    hits = []
    allowed = allowlist()
    if a.history:
        hits += history_hits(a.history, terms or [], allowed)
    elif a.message:
        text = scrub(Path(a.message).read_text(errors="replace"), allowed)
        low = text.lower()
        hits += [f"commit message: contains a blocklisted term (term not shown)" for t in terms or [] if t in low]
        hits += [f"commit message: matches pattern '{n}'" for n, pat in PATTERNS.items() if pat.search(text)]
    for f in ([] if (a.message or a.history) else files(a.staged)):
        if f.suffix.lower() in SKIP_EXT or not f.is_file() or f.name == "LICENSE":
            continue
        try:
            text = scrub(f.read_text(errors="replace"), allowed)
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
