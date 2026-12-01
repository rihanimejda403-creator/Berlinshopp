#!/usr/bin/env bash
# Local backup + off-server copy. The member list is the most valuable asset (section 4).
set -euo pipefail
cd "$(dirname "$0")/.."
FILE=$(.venv/bin/python -m berlin_nights.backup --dir data/backups --keep 14)
# Off-server target is an open decision (section 10). Set BACKUP_REMOTE in the
# crontab env, e.g. an rclone remote "storagebox:berlin-nights" or "user@host:/backups".
if [ -n "${BACKUP_REMOTE:-}" ]; then
  if command -v rclone >/dev/null; then rclone copy "$FILE" "$BACKUP_REMOTE"
  else scp -q "$FILE" "$BACKUP_REMOTE"; fi
else
  echo "WARNING: BACKUP_REMOTE not set, backup is only on this server" >&2
fi
