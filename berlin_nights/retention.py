"""Delete old applications, as promised in the privacy policy (daily cron).

    python -m berlin_nights.retention [--days 90]

Removes rejected requests and requests that were never finished (consent
given but no selfie, etc.) once they are older than --days. Approved and
banned members are kept: approved ones are the member list (section 4),
banned ones must stay banned.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from .config import load_settings
from .db import Database

PURGE = ("rejected", "consented", "awaiting_selfie")


def purge_old(db: Database, now: datetime, days: int = 90) -> int:
    cutoff = (now - timedelta(days=days)).replace(microsecond=0).isoformat()
    marks = ",".join("?" * len(PURGE))
    return db.conn.execute(
        f"DELETE FROM applications WHERE status IN ({marks}) AND updated_at < ?",
        (*PURGE, cutoff)).rowcount


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    args = ap.parse_args(argv)
    settings = load_settings()
    n = purge_old(Database(settings.db_path), datetime.now(timezone.utc), args.days)
    print(f"retention: deleted {n} old request(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
