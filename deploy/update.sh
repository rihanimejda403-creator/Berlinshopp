#!/usr/bin/env bash
# Pull the latest code from GitHub, run the tests, restart the bots.
# The bots are only restarted if the tests pass.
#
#   sudo bash /opt/berlin-nights/deploy/update.sh
set -euo pipefail
APP=/opt/berlin-nights
SVC=berlin
as_svc() { sudo -u "$SVC" -H "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }

BEFORE=$(as_svc git -C "$APP" rev-parse --short HEAD)
as_svc git -C "$APP" pull --ff-only
AFTER=$(as_svc git -C "$APP" rev-parse --short HEAD)
echo "==> $BEFORE -> $AFTER"

as_svc "$APP/.venv/bin/pip" install -q -r "$APP/requirements-dev.txt"
if ! (cd "$APP" && as_svc .venv/bin/python -m pytest -q -p no:cacheprovider); then
  echo "Tests FAILED. Bots not restarted. To go back: sudo -u $SVC git -C $APP reset --hard $BEFORE"
  exit 1
fi

cp "$APP"/deploy/systemd/*.service /etc/systemd/system/
systemctl daemon-reload
as_svc crontab "$APP/deploy/crontab"
systemctl restart berlin-nights-poster berlin-nights-gatekeeper
sleep 3
systemctl --no-pager --lines=0 status berlin-nights-poster berlin-nights-gatekeeper
