#!/usr/bin/env bash
# Install the chief of staff on the VPS. Safe to run again.
#   sudo bash /opt/berlin-nights/deploy/cos/install.sh
# Needs: deploy/install.sh done first (the app in /opt/berlin-nights).
set -euo pipefail
APP=/opt/berlin-nights
COS=$APP/deploy/cos
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }
[ -d "$APP/.venv" ] || { echo "Run deploy/install.sh first."; exit 1; }

echo "==> User 'cos' (no sudo, can't read .env or the database)"
id cos >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/cos --shell /bin/bash cos
install -d -m 700 -o cos -g cos /var/lib/berlin-cos /var/lib/berlin-cos/reports

echo "==> Claude Code for 'cos'"
if [ ! -x /home/cos/.local/bin/claude ]; then
  sudo -u cos -H bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
fi
sudo -u cos -H /home/cos/.local/bin/claude --version

echo "==> Command and timers"
install -m 755 "$COS/cos" /usr/local/bin/cos
cp "$COS"/berlin-cos-*.service "$COS"/berlin-cos-*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now berlin-cos-report.timer berlin-cos-check.timer >/dev/null
systemctl list-timers --no-pager 'berlin-cos-*' | head -n 4

if [ ! -s /home/cos/.cos.env ] || ! grep -q '^CLAUDE_CODE_OAUTH_TOKEN=.' /home/cos/.cos.env; then
  echo
  echo "Last step: connect it to your Claude account:  sudo cos login"
  echo "Then test:                                      sudo cos report"
else
  echo "==> Already logged in. Test: sudo cos report"
fi
