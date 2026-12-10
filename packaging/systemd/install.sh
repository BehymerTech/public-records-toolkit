#!/usr/bin/env bash
# Install the web UI as a systemd service. Run as root (sudo). Does NOT enable or start it; it prints the commands.
#   sudo packaging/systemd/install.sh --user joe --case /path/to/case [--port 8770] [--host ::]
#   sudo packaging/systemd/install.sh --uninstall
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
unit=/etc/systemd/system/public-records-toolkit-ui.service
envf=/etc/default/public-records-toolkit-ui
user="" case_dir="" port=8770 host="::"
while [ $# -gt 0 ]; do
  case "$1" in
    --user) user="$2"; shift 2;; --case) case_dir="$2"; shift 2;;
    --port) port="$2"; shift 2;; --host) host="$2"; shift 2;;
    --uninstall) systemctl disable --now public-records-toolkit-ui.service 2>/dev/null || true
                 rm -f "$unit"; systemctl daemon-reload; echo "removed $unit (kept $envf)"; exit 0;;
    *) echo "unknown option $1" >&2; exit 2;;
  esac
done
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
[ -n "$user" ] && [ -n "$case_dir" ] || { echo "need --user and --case" >&2; exit 2; }
id "$user" >/dev/null || { echo "no such user: $user" >&2; exit 2; }
[ -d "$case_dir" ] || { echo "case folder not found: $case_dir" >&2; exit 2; }
py="$(command -v python3)"
python3 "$repo/tools/render_systemd_unit.py" --user "$user" --case "$case_dir" --repo "$repo" --python "$py" > "$unit"
if [ -e "$envf" ]; then echo "kept existing $envf"; else
  python3 "$repo/tools/render_systemd_unit.py" --user "$user" --case "$case_dir" --port "$port" --host "$host" --env-file > "$envf"
fi
systemctl daemon-reload
echo "installed $unit"
echo "next:  sudo systemctl enable --now public-records-toolkit-ui     # start now and at every boot"
echo "logs:  journalctl -u public-records-toolkit-ui -f"
