#!/usr/bin/env bash
# Collects the facts the chief of staff reports on. Runs as root, read-only.
# Never reads .env, site.env or any secret. Output: plain text sections.
set -uo pipefail
APP=/opt/berlin-nights
SITE_ENV=/etc/berlin-nights/site.env
PY="$APP/.venv/bin/python"
sec() { printf '\n## %s\n' "$1"; }

sec "Time"
date -u +"%Y-%m-%d %H:%M UTC"; TZ=Europe/Berlin date +"%Y-%m-%d %H:%M Berlin"

sec "Services"
for s in berlin-nights-poster berlin-nights-gatekeeper nginx cron; do
  printf '%-26s %-9s since %s, restarts %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null)" \
    "$(systemctl show -p ActiveEnterTimestamp --value "$s" 2>/dev/null)" \
    "$(systemctl show -p NRestarts --value "$s" 2>/dev/null)"
done

sec "Bot log problems (24 h)"
for s in poster gatekeeper; do
  lines=$(journalctl -u "berlin-nights-$s" --since -24h --no-pager -q -o cat 2>/dev/null | grep -E "ERROR|CRITICAL|Traceback|Conflict" || true)
  echo "$s: $(printf '%s' "$lines" | grep -c . ) problem line(s)"
  printf '%s\n' "$lines" | tail -n 5 | cut -c1-220
done

sec "Scraper (last runs)"
tail -n 4 "$APP/data/scraper.log" 2>/dev/null | cut -c1-220 || echo "no scraper.log yet"

sec "Backups"
newest=$(ls -1t "$APP"/data/backups/berlin_nights-*.db.gz 2>/dev/null | head -1)
if [ -n "$newest" ]; then
  echo "newest: $(basename "$newest"), $(( ( $(date +%s) - $(stat -c %Y "$newest") ) / 3600 )) h old, $(ls "$APP"/data/backups/*.db.gz | wc -l) kept"
else echo "newest: none"; fi
grep -q '^BACKUP_REMOTE=.' <(crontab -u berlin -l 2>/dev/null) && echo "off-server copy: configured" || echo "off-server copy: NOT configured"
tail -n 2 "$APP/data/backup.log" 2>/dev/null | cut -c1-200

sec "Numbers (bots)"
if [ -x "$PY" ] && [ -f "$APP/.env" ]; then
  sudo -u berlin -H env BN_ENV_FILE="$APP/.env" bash -c "cd $APP && $PY -m berlin_nights.digest" 2>&1 | tail -n 30
else echo "bots not configured yet (.env missing)"; fi

sec "Website"
if [ -f "$SITE_ENV" ]; then
  domain=$(cd "$APP" && "$PY" -m berlin_nights.site_render check "$SITE_ENV" 2>/dev/null)
  if [ -n "$domain" ]; then
    echo "https://$domain -> HTTP $(curl -s -o /dev/null -w '%{http_code} in %{time_total}s' --max-time 15 "https://$domain/" || echo failed)"
    cert="/etc/letsencrypt/live/$domain/fullchain.pem"
    if [ -f "$cert" ]; then
      end=$(openssl x509 -enddate -noout -in "$cert" | cut -d= -f2)
      echo "certificate: $(( ( $(date -d "$end" +%s) - $(date +%s) ) / 86400 )) days left"
    else echo "certificate: none yet"; fi
  else echo "site.env invalid"; fi
else echo "website not set up yet"; fi

sec "Code"
git -C "$APP" log -1 --format='running %h "%s" (%cr)' 2>/dev/null
if sudo -u berlin -H git -C "$APP" fetch -q origin main 2>/dev/null; then
  echo "commits on GitHub not deployed yet: $(git -C "$APP" rev-list --count HEAD..origin/main)"
else echo "git fetch failed (deploy key / network)"; fi

sec "Server"
uptime -p; echo "load: $(cut -d' ' -f1-3 /proc/loadavg)"
df -h / | awk 'NR==2{print "disk: "$5" used ("$4" free)"}'
free -m | awk '/Mem:/{printf "memory: %d%% used of %d MB\n", $3*100/$2, $2}'
echo "updates pending: $(apt-get -s -o Debug::NoLocking=1 upgrade 2>/dev/null | grep -c '^Inst') (security: $(apt-get -s -o Debug::NoLocking=1 upgrade 2>/dev/null | grep '^Inst' | grep -ci security))"
[ -f /var/run/reboot-required ] && echo "REBOOT REQUIRED" || echo "no reboot needed"

sec "Security"
ufw status 2>/dev/null | head -n 1
echo "allowed: $(ufw status 2>/dev/null | awk 'NR>4 && $2=="ALLOW"{print $1}' | sort -u | tr '\n' ' ')"
sshd -T 2>/dev/null | grep -E '^(passwordauthentication|permitrootlogin) '
echo "failed SSH logins (24 h): $(journalctl -u ssh --since -24h --no-pager -q 2>/dev/null | grep -cE 'Failed password|Invalid user|authentication failure')"
