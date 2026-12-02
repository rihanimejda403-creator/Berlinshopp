#!/usr/bin/env bash
# Chief of staff runner (root, from systemd timers or `cos`).
#   run.sh report   collect facts -> Claude writes the report -> Telegram to admins
#   run.sh check    quick health check; messages admins only when the state changes
set -uo pipefail
APP=/opt/berlin-nights
COS=/opt/berlin-nights/deploy/cos
STATE=/var/lib/berlin-cos
MODE="${1:-report}"
mkdir -p "$STATE/reports"; chown -R cos:cos "$STATE"; chmod 700 "$STATE"

notify() {  # $1 = title, text on stdin
  sudo -u berlin -H env BN_ENV_FILE="$APP/.env" bash -c "cd $APP && .venv/bin/python -m berlin_nights.notify --title \"$1\""
}

problems() {  # deterministic checks, one line per problem
  for s in berlin-nights-poster berlin-nights-gatekeeper nginx; do
    systemctl is-enabled -q "$s" 2>/dev/null && ! systemctl is-active -q "$s" && echo "service $s is DOWN"
  done
  pct=$(df --output=pcent / | tail -1 | tr -dc 0-9); [ "${pct:-0}" -ge 85 ] && echo "disk ${pct}% full"
  log="$APP/data/scraper.log"
  [ -f "$log" ] && [ $(( $(date +%s) - $(stat -c %Y "$log") )) -gt 7200 ] && echo "scraper has not run for 2 h"
  newest=$(ls -1t "$APP"/data/backups/*.db.gz 2>/dev/null | head -1)
  [ -f "$APP/.env" ] && { [ -z "$newest" ] || [ $(( $(date +%s) - $(stat -c %Y "$newest") )) -gt 129600 ]; } && echo "no backup in 36 h"
  if [ -f /etc/berlin-nights/site.env ]; then
    d=$(cd "$APP" && .venv/bin/python -m berlin_nights.site_render check /etc/berlin-nights/site.env 2>/dev/null)
    if [ -n "$d" ] && [ -f "/etc/letsencrypt/live/$d/fullchain.pem" ]; then
      code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "https://$d/" || true)
      [ "$code" = "200" ] || echo "website https://$d answers HTTP ${code:-none}"
    fi
  fi
  true
}

if [ "$MODE" = "check" ]; then
  now=$(problems)
  before=$(cat "$STATE/last_check" 2>/dev/null || true)
  if [ "$now" != "$before" ]; then
    if [ -n "$now" ]; then printf '%s\n' "$now" | notify "🚨 Chief of staff: problem detected"
    else echo "Everything is running again." | notify "✅ Chief of staff: recovered"; fi
    # remember the state only once the message arrived, so a failed alert is retried
    [ $? -eq 0 ] && printf '%s' "$now" > "$STATE/last_check"
  fi
  exit 0
fi

# report
day=$(TZ=Europe/Berlin date +%F)
bash "$COS/collect.sh" > "$STATE/facts.txt" 2>&1
chown cos:cos "$STATE/facts.txt"; chmod 600 "$STATE/facts.txt"
report=$(sudo -u cos -H bash -c '
  set -a; [ -f ~/.cos.env ] && . ~/.cos.env; set +a
  cd /var/lib/berlin-cos
  timeout 300 ~/.local/bin/claude -p "$(cat /opt/berlin-nights/deploy/cos/prompt.md)" --tools "" < facts.txt
' 2> "$STATE/claude.err")
if [ -z "$report" ]; then
  report="Claude couldn't write today's report ($(head -c 200 "$STATE/claude.err" | tr '\n' ' ')).
Fix: sudo cos login. Automatic checks found:
$(problems | sed 's/^/• /')
$( [ -z "$(problems)" ] && echo '• nothing wrong')"
fi
printf '%s\n' "$report" > "$STATE/reports/$day.md"
ls -1t "$STATE"/reports/*.md 2>/dev/null | tail -n +31 | xargs -r rm -f
printf '%s\n' "$report" | notify "🗂 Chief of staff · $day"
