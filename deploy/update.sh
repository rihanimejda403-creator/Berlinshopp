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
  # Roll back at once: the cron scraper runs straight from the files on disk.
  as_svc git -C "$APP" reset -q --hard "$BEFORE"
  as_svc "$APP/.venv/bin/pip" install -q -r "$APP/requirements-dev.txt"
  echo "Tests FAILED on $AFTER. Rolled back to $BEFORE; bots NOT restarted (still running $BEFORE)."
  exit 1
fi

cp "$APP"/deploy/systemd/*.service /etc/systemd/system/
if [ -x /usr/local/bin/cos ]; then   # chief of staff installed: refresh its command and timers
  install -m 755 "$APP/deploy/cos/cos" /usr/local/bin/cos
  cp "$APP"/deploy/cos/berlin-cos-*.service "$APP"/deploy/cos/berlin-cos-*.timer /etc/systemd/system/
fi
systemctl daemon-reload
as_svc crontab "$APP/deploy/crontab"
install -m 644 "$APP/deploy/logrotate" /etc/logrotate.d/berlin-nights
chmod +x "$APP/deploy/"*.sh
systemctl restart berlin-nights-poster berlin-nights-gatekeeper
if [ -f /etc/berlin-nights/site.env ]; then   # website installed: re-render pages from the new code
  bash "$APP/deploy/site.sh" --render || echo "WARNING: website re-render failed (bots are updated)"
fi
sleep 3
systemctl --no-pager --lines=0 status berlin-nights-poster berlin-nights-gatekeeper
