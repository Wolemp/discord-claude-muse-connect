#!/usr/bin/env bash
# Day-to-day commands for the bridge on Linux.
#   bash scripts/linux/manage.sh check [--ping] | login-check | start | stop | restart | status | logs [N]
# Uses the system service if /etc/systemd/system/dcm-bridge.service exists, else the systemd --user one.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="$ROOT/.venv/bin/python"
CONF="${DCM_ENV_FILE:-$HOME/.config/dcm/chat.env}"
LOG="${DCM_STATE_DIR:-$HOME/.dcm}/bridge.log"
if [ -f /etc/systemd/system/dcm-bridge.service ]; then SC=(sudo systemctl); JC=(sudo journalctl -u dcm-bridge)
else SC=(systemctl --user); JC=(journalctl --user -u dcm-bridge); fi

case "${1:-status}" in
  check)       "$PY" "$ROOT/bridge/minibridge.py" --env "$CONF" --check ${2:+"$2"} ;;
  login-check) "$PY" "$ROOT/bridge/minibridge.py" --env "$CONF" --login-check ;;
  start)       "${SC[@]}" start dcm-bridge ;;
  stop)        "${SC[@]}" stop dcm-bridge ;;
  restart)     "${SC[@]}" restart dcm-bridge ;;
  status)      "${SC[@]}" status dcm-bridge --no-pager || true; [ -f "$LOG" ] && tail -n 5 "$LOG" ;;
  logs)        if [ -f "$LOG" ]; then tail -n "${2:-40}" "$LOG"; else "${JC[@]}" -n "${2:-40}" --no-pager; fi ;;
  *) echo "usage: manage.sh check [--ping] | login-check | start | stop | restart | status | logs [N]" >&2; exit 2 ;;
esac
