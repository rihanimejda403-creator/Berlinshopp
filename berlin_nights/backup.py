"""Daily database backup. Run from cron; see deploy/backup.sh for the off-server copy.

    python -m berlin_nights.backup [--dir data/backups] [--keep 14]
"""
from __future__ import annotations

import argparse
import gzip
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from .alerts import send_alert_sync
from .config import load_settings
from .db import Database


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/backups")
    ap.add_argument("--keep", type=int, default=14)
    args = ap.parse_args(argv)
    settings = load_settings()
    out_dir = Path(args.dir)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    raw = out_dir / f"berlin_nights-{stamp}.db"
    try:
        db = Database(settings.db_path)
        db.backup_to(raw)
        db.close()
        with open(raw, "rb") as src, gzip.open(f"{raw}.gz", "wb") as dst:
            shutil.copyfileobj(src, dst)
        raw.unlink()
    except Exception as e:  # noqa: BLE001 - any failure must reach the admins
        send_alert_sync(settings, f"Backup failed: {e}")
        return 1
    for old in sorted(out_dir.glob("berlin_nights-*.db.gz"))[:-args.keep]:
        old.unlink()
    print(f"{raw}.gz")
    return 0


if __name__ == "__main__":
    sys.exit(main())
