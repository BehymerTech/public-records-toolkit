#!/usr/bin/env bash
# Install the web UI as a systemd service. Run as root (sudo). Does NOT enable or start it; it prints the commands.
#   sudo packaging/systemd/install.sh --user joe --case /path/to/case [--port 8770] [--host ::]      system service
#        packaging/systemd/install.sh --user-service --case /path/to/case [--port 8770]             per-user service, no root
#   sudo packaging/systemd/install.sh --uninstall           |   packaging/systemd/install.sh --user-service --uninstall
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
unit=/etc/systemd/system/public-records-toolkit-ui.service
envf=/etc/default/public-records-toolkit-ui
user="" case_dir="" port=8770 host="::" scope=system uninstall=0
while [ $# -gt 0 ]; do
  case "$1" in
    --user) user="$2"; shift 2;; --case) case_dir="$2"; shift 2;;
    --port) port="$2"; shift 2;; --host) host="$2"; shift 2;;
    --user-service) scope=user; shift;;
    --uninstall) uninstall=1; shift;;
    *) echo "unknown option $1" >&2; exit 2;;
  esac
done
if [ "$scope" = user ]; then
  unit="$HOME/.config/systemd/user/public-records-toolkit-ui.service"; envf="$HOME/.config/public-records-toolkit/ui.env"; ctl="systemctl --user"
else
  ctl="systemctl"
fi
if [ "$uninstall" = 1 ]; then
  $ctl disable --now public-records-toolkit-ui.service 2>/dev/null || true
  rm -f "$unit"; $ctl daemon-reload; echo "removed $unit (kept $envf)"; exit 0
fi
[ "$scope" = user ] || [ "$(id -u)" -eq 0 ] || { echo "run with sudo (or use --user-service)" >&2; exit 1; }
[ -n "$case_dir" ] || { echo "need --case" >&2; exit 2; }
if [ "$scope" = system ]; then
  [ -n "$user" ] || { echo "need --user (or use --user-service)" >&2; exit 2; }
  id "$user" >/dev/null || { echo "no such user: $user" >&2; exit 2; }
fi
[ -d "$case_dir" ] || { echo "case folder not found: $case_dir" >&2; exit 2; }
py="$(command -v python3)"
mkdir -p "$(dirname "$unit")" "$(dirname "$envf")"
if [ "$scope" = system ]; then   # the unit may write here (the browser service's saved logins); it must exist for the sandbox to allow it
  data="$(getent passwd "$user" | cut -d: -f6)/.local/share/public-records-toolkit"
  sudo -u "$user" mkdir -p "$data/browser" 2>/dev/null || mkdir -p "$data/browser" && chown -R "$user" "$data"
fi
python3 "$repo/tools/render_systemd_unit.py" --scope "$scope" --user "$user" --case "$case_dir" --repo "$repo" --python "$py" > "$unit"
if [ -e "$envf" ]; then echo "kept existing $envf"; else
  python3 "$repo/tools/render_systemd_unit.py" --scope "$scope" --user "$user" --case "$case_dir" --port "$port" --host "$host" --env-file > "$envf"
fi
$ctl daemon-reload
echo "installed $unit"
if [ "$scope" = user ]; then
  echo "next:  systemctl --user enable --now public-records-toolkit-ui     # start now and at every login"
  echo "boot:  loginctl enable-linger $USER                                # also start at boot, before anyone logs in"
  echo "logs:  journalctl --user -u public-records-toolkit-ui -f"
else
  echo "next:  sudo systemctl enable --now public-records-toolkit-ui     # start now and at every boot"
  echo "logs:  journalctl -u public-records-toolkit-ui -f"
fi
