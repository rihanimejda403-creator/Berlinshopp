#!/usr/bin/env bash
# Telegram connection helper on the server (runs as the 'berlin' user with the server .env).
#   sudo bash /opt/berlin-nights/deploy/tg.sh check             # verify tokens, chats, rights, admins
#   sudo bash /opt/berlin-nights/deploy/tg.sh ids gatekeeper    # list chat IDs (stops the bots first)
#   sudo bash /opt/berlin-nights/deploy/tg.sh ids poster
set -euo pipefail
APP=/opt/berlin-nights
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }
[ -f "$APP/.env" ] || { echo "No $APP/.env yet: sudo -u berlin nano $APP/.env"; exit 1; }
run() { sudo -u berlin -H env BN_ENV_FILE="$APP/.env" bash -c "cd $APP && .venv/bin/python -m berlin_nights.telegram_check $*"; }
case "${1:-check}" in
  check) run check ;;
  ids)
    bot="${2:?usage: tg.sh ids poster|gatekeeper}"
    echo "Stopping the bots for a moment (Telegram allows one reader per bot)..."
    systemctl stop berlin-nights-poster berlin-nights-gatekeeper 2>/dev/null || true
    run ids "$bot" || true
    echo; echo "Bots stay stopped. Start them after filling in the IDs:"
    echo "  sudo systemctl start berlin-nights-poster berlin-nights-gatekeeper" ;;
  *) sed -n '2,5p' "$0" ;;
esac
