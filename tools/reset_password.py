#!/usr/bin/env python3
"""Reset a local account's password from the command line (for a lost password; needs access to the case folder, which is the proof of ownership). Standard library only.
usage: reset_password.py <case_dir> [username]        lists the accounts when no username is given; otherwise asks for the new password (typed twice, not shown)
The account is re-enabled if it was disabled, and every session it had is ended, so it must sign in again."""
import getpass, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datastore import users

def main(argv):
    if len(argv) < 2:
        print(__doc__); return 2
    case = Path(argv[1])
    if not users.path(case).exists():
        print(f"no accounts yet in {case} (nothing to reset)"); return 1
    if len(argv) < 3:
        for u in users.listing(case):
            print(f"{u['username']:20} {u['role']:13} {'disabled' if u['disabled'] else 'active'}")
        return 0
    name = argv[2].strip().lower()
    if name not in {u["username"] for u in users.listing(case)}:
        print(f"no such account: {name}"); return 1
    p1 = getpass.getpass("New password (10+ characters): "); p2 = getpass.getpass("Again: ")
    if p1 != p2:
        print("the two entries differ; nothing changed"); return 1
    try:
        users.update(case, name, password=p1, disabled=False)
    except ValueError as e:
        print(e); return 1
    print(f"password set for {name}; sign in with it")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
