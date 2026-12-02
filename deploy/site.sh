#!/usr/bin/env bash
# Landing site on this VPS: nginx + free HTTPS (Let's Encrypt). Safe to run again.
#
#   sudo bash /opt/berlin-nights/deploy/site.sh            # install / repair everything
#   sudo bash /opt/berlin-nights/deploy/site.sh --render   # only re-render pages (update.sh uses this)
#
# Settings: /etc/berlin-nights/site.env (created from deploy/site.env.example on the first run).
# DNS first: A records for <domain> and www.<domain> must point to this server.
set -euo pipefail

APP=/opt/berlin-nights
ENV_FILE=/etc/berlin-nights/site.env
WEB=/var/www/berlin-site
CONF=/etc/nginx/sites-available/berlin-site
PY="$APP/.venv/bin/python"
MODE="${1:-full}"

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }
cd "$APP"
render() { "$PY" -m berlin_nights.site_render "$@"; }

install -d -m 755 /etc/berlin-nights
if [ ! -f "$ENV_FILE" ]; then
  install -m 600 deploy/site.env.example "$ENV_FILE"
  echo "Created $ENV_FILE. Fill in your details, then run this script again:"
  echo "  sudo nano $ENV_FILE"
  exit 2
fi
chmod 600 "$ENV_FILE"

DOMAIN=$(render check "$ENV_FILE") || { echo "Fix $ENV_FILE (see the error above)."; exit 1; }
CERT="/etc/letsencrypt/live/$DOMAIN/fullchain.pem"

if [ "$MODE" != "--render" ]; then
  echo "==> Packages (nginx, certbot)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get install -y -q nginx certbot >/dev/null
  rm -f /etc/nginx/sites-enabled/default
  echo "==> Firewall: open 80 and 443"
  ufw allow 'Nginx Full' >/dev/null
fi

echo "==> Pages"
install -d -m 755 "$WEB"
render site "$ENV_FILE" site "$WEB"

apply_nginx() {
  render nginx "$ENV_FILE" "deploy/nginx/$1" "$CONF"
  ln -sf "$CONF" /etc/nginx/sites-enabled/berlin-site
  nginx -t -q
  systemctl reload-or-restart nginx
}

if [ -f "$CERT" ]; then apply_nginx site-https.conf; else apply_nginx site-http.conf; fi
[ "$MODE" = "--render" ] && { echo "==> Site re-rendered for $DOMAIN"; exit 0; }

if [ ! -f "$CERT" ]; then
  echo "==> DNS check for $DOMAIN"
  MYIP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}')
  ok=1
  for host in "$DOMAIN" "www.$DOMAIN"; do
    ip=$(getent ahostsv4 "$host" | awk 'NR==1{print $1}')
    echo "   $host -> ${ip:-<none>} (this server: $MYIP)"
    [ "$ip" = "$MYIP" ] || ok=0
  done
  if [ "$ok" -ne 1 ] && [ "${SKIP_DNS_CHECK:-0}" != "1" ]; then
    cat <<EOF

DNS doesn't point here yet. At your domain registrar (hPanel -> Domains -> DNS), set:
   A   @     $MYIP
   A   www   $MYIP
Remove other A/AAAA records for @ and www. Changes can take up to a few hours.
The site already works over plain HTTP on the IP. Run this script again once DNS is right.
(If the server is behind NAT and the check is wrong: SKIP_DNS_CHECK=1 sudo -E bash $0)
EOF
    exit 3
  fi

  echo "==> HTTPS certificate (Let's Encrypt)"
  EMAIL=$(render value "$ENV_FILE" LETSENCRYPT_EMAIL)
  certbot certonly --webroot -w "$WEB" -d "$DOMAIN" -d "www.$DOMAIN" \
    --non-interactive --agree-tos -m "$EMAIL" --deploy-hook "systemctl reload nginx"
  apply_nginx site-https.conf
fi

echo "==> Check"
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "https://$DOMAIN/" || true)
echo "   https://$DOMAIN/ -> HTTP $code"
echo "   Certificate renews automatically (certbot.timer)."
[ "$code" = "200" ] || { echo "Site not answering 200 yet. Check: sudo nginx -t; sudo tail /var/log/nginx/error.log"; exit 1; }
echo "==> Done. Set PRIVACY_URL=https://$DOMAIN/privacy in /opt/berlin-nights/.env"
