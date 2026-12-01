#!/usr/bin/env bash
# One-time server setup for a fresh Ubuntu 24.04 VPS. Safe to run again.
#
#   sudo bash install.sh git@github.com:<you>/berlin-nights.git
#
# What it does:
#   1. installs git, python, sqlite, firewall, automatic security updates
#   2. creates a 'berlin' service user with a read-only GitHub deploy key
#   3. clones the repo to /opt/berlin-nights, creates the venv, runs the tests
#   4. installs the systemd services (both bots) and the crontab (scraper, backup)
# The bots only start once /opt/berlin-nights/.env exists (you create it by hand).
set -euo pipefail

REPO="${1:?usage: sudo bash install.sh git@github.com:<you>/berlin-nights.git}"
APP=/opt/berlin-nights
SVC=berlin
HOME_DIR=/home/$SVC
KEY=$HOME_DIR/.ssh/id_ed25519
as_svc() { sudo -u "$SVC" -H "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }

echo "==> Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y -q
apt-get install -y -q git openssh-client cron python3 python3-venv sqlite3 ufw unattended-upgrades

echo "==> Service user"
id "$SVC" >/dev/null 2>&1 || useradd --system --create-home --home-dir "$HOME_DIR" --shell /bin/bash "$SVC"
install -d -m 700 -o "$SVC" -g "$SVC" "$HOME_DIR/.ssh"

echo "==> GitHub deploy key"
if [ ! -f "$KEY" ]; then
  as_svc ssh-keygen -q -t ed25519 -N "" -C "berlin-nights-vps-deploy" -f "$KEY"
fi
# GitHub's published host key (docs.github.com, "GitHub's SSH key fingerprints")
KNOWN="github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
grep -qxF "$KNOWN" "$HOME_DIR/.ssh/known_hosts" 2>/dev/null || echo "$KNOWN" >> "$HOME_DIR/.ssh/known_hosts"
chown "$SVC:$SVC" "$HOME_DIR/.ssh/known_hosts"

if ! as_svc git ls-remote "$REPO" >/dev/null 2>&1; then
  echo
  echo "The server can't read the repo yet. Add this key on GitHub:"
  echo "  repo -> Settings -> Deploy keys -> Add deploy key (leave 'Allow write access' OFF)"
  echo
  cat "$KEY.pub"
  echo
  echo "Then run this script again."
  exit 2
fi

echo "==> Code"
install -d -o "$SVC" -g "$SVC" "$APP"
if [ -d "$APP/.git" ]; then
  as_svc git -C "$APP" pull --ff-only
else
  as_svc git clone "$REPO" "$APP"
fi
install -d -m 700 -o "$SVC" -g "$SVC" "$APP/data"

echo "==> Python environment and tests"
[ -x "$APP/.venv/bin/python" ] || as_svc python3 -m venv "$APP/.venv"
as_svc "$APP/.venv/bin/pip" install -q --upgrade pip
as_svc "$APP/.venv/bin/pip" install -q -r "$APP/requirements-dev.txt"
(cd "$APP" && as_svc .venv/bin/python -m pytest -q -p no:cacheprovider)

echo "==> systemd services and crontab"
cp "$APP"/deploy/systemd/*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable berlin-nights-poster berlin-nights-gatekeeper >/dev/null
as_svc crontab "$APP/deploy/crontab"
install -m 644 "$APP/deploy/logrotate" /etc/logrotate.d/berlin-nights
chmod +x "$APP/deploy/"*.sh

echo "==> Firewall (bots use polling: no open ports needed besides SSH)"
ufw allow OpenSSH >/dev/null
ufw --force enable >/dev/null

if [ -f "$APP/.env" ]; then
  chown "$SVC:$SVC" "$APP/.env"; chmod 600 "$APP/.env"
  systemctl restart berlin-nights-poster berlin-nights-gatekeeper
  echo "==> Bots restarted. Check: sudo systemctl status berlin-nights-poster berlin-nights-gatekeeper"
else
  cat <<EOF

==> Almost done. Create the settings file (start with your TEST bots and chats, rule 8):
    sudo -u $SVC cp $APP/.env.example $APP/.env
    sudo -u $SVC nano $APP/.env
    sudo chmod 600 $APP/.env
    sudo -u $SVC cp $APP/sources.example.toml $APP/sources.toml   # then edit it
    sudo systemctl start berlin-nights-poster berlin-nights-gatekeeper
EOF
fi
