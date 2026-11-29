#!/usr/bin/env bash
# Install the bridge on Linux (a VM or a PC).
#   bash scripts/linux/install.sh            # for the current user: systemd --user service
#   sudo bash scripts/linux/install.sh --system USER   # system service that runs as USER (recommended on a VM)
# Needs: python3 (3.10+) with venv. Re-running is safe.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MODE=user
RUN_AS="${USER:-$(id -un)}"
if [ "${1:-}" = "--system" ]; then
  MODE=system
  RUN_AS="${2:?usage: sudo bash install.sh --system USER}"
  [ "$(id -u)" -eq 0 ] || { echo "--system needs sudo" >&2; exit 1; }
fi
HOME_OF=$(getent passwd "$RUN_AS" | cut -d: -f6)
CONF="$HOME_OF/.config/dcm/chat.env"
PY="${PYTHON:-python3}"

as_user() { if [ "$MODE" = system ]; then sudo -u "$RUN_AS" -H "$@"; else "$@"; fi; }

# 1) venv + dependencies (owned by the user that runs the bridge)
[ "$MODE" = system ] && chown -R "$RUN_AS" "$ROOT"
as_user "$PY" -m venv "$ROOT/.venv"
as_user "$ROOT/.venv/bin/python" -m pip install --upgrade --quiet pip
as_user "$ROOT/.venv/bin/python" -m pip install --upgrade --quiet -r "$ROOT/bridge/requirements.txt"

# 2) config file, readable only by that user
as_user mkdir -p "$(dirname "$CONF")"
as_user chmod 700 "$(dirname "$CONF")"
if [ ! -f "$CONF" ]; then
  as_user cp "$ROOT/config/chat.env.example" "$CONF"
  echo "created $CONF (fill it in)"
fi
as_user chmod 600 "$CONF"

# 3) service
UNIT_BODY="[Unit]
Description=discord-claude-muse-connect bridge
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$ROOT
ExecStart=$ROOT/.venv/bin/python $ROOT/bridge/minibridge.py --env $CONF
Restart=always
RestartSec=30
Environment=PYTHONUNBUFFERED=1
Environment=PATH=$HOME_OF/.local/bin:/usr/local/bin:/usr/bin:/bin"

if [ "$MODE" = system ]; then
  printf '%s\nUser=%s\n\n[Install]\nWantedBy=multi-user.target\n' "$UNIT_BODY" "$RUN_AS" > /etc/systemd/system/dcm-bridge.service
  systemctl daemon-reload
  echo "installed /etc/systemd/system/dcm-bridge.service (runs as $RUN_AS)"
  echo "next: edit $CONF, then:"
  echo "  sudo -u $RUN_AS -H $ROOT/.venv/bin/python $ROOT/bridge/minibridge.py --env $CONF --check --ping"
  echo "  sudo systemctl enable --now dcm-bridge"
else
  mkdir -p "$HOME/.config/systemd/user"
  printf '%s\n\n[Install]\nWantedBy=default.target\n' "$UNIT_BODY" > "$HOME/.config/systemd/user/dcm-bridge.service"
  if systemctl --user daemon-reload 2>/dev/null; then
    echo "installed ~/.config/systemd/user/dcm-bridge.service"
    echo "next: edit $CONF, then:"
    echo "  $ROOT/.venv/bin/python $ROOT/bridge/minibridge.py --check --ping"
    echo "  systemctl --user enable --now dcm-bridge"
    echo "  sudo loginctl enable-linger $USER   # keep it running after you log out"
  else
    echo "systemd --user is not available here. Use cron instead (see scripts/linux/cron.example)."
  fi
fi
