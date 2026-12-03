#!/usr/bin/env bash
# Daily database backup. The file lists member Telegram IDs: treat it as sensitive.
# Cron example:  15 4 * * * bots /opt/berlin-nights/deploy/backup.sh
# Off-server copy: set BACKUP_TARGET (for example user@host:/backups/berlin-nights/) and encrypt it first if the target is not yours.
set -euo pipefail
cd /opt/berlin-nights
mkdir -p backups
./venv/bin/python - <<'PY'
import datetime, sqlite3
src = sqlite3.connect("data.db")
dst = sqlite3.connect(f"backups/data-{datetime.date.today()}.db")
src.backup(dst)
dst.close(); src.close()
PY
find backups -name 'data-*.db' -mtime +14 -delete
if [ -n "${BACKUP_TARGET:-}" ]; then rsync -a backups/ "$BACKUP_TARGET"; fi
