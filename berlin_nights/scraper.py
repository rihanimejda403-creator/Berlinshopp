"""Scraper run: fetch every source once, queue new items. Run from cron.

    BN_ENV_FILE=.env.test python -m berlin_nights.scraper [--dry-run]

New items get status:
  flagged   content filter hit something (rule 1) -> admin must read it
  approved  clean and AUTO_APPROVE=true
  pending   clean, waiting for /approve (default while reviewing by hand)
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from . import content_filter
from .alerts import quiet_http_logs, send_alert_sync
from .captions import build_caption, make_summary
from .config import Settings, load_settings
from .db import Database, now_iso
from .sources import Item, Robots, SourceError, load_sources
from .textutil import clean_text, normalize_url

log = logging.getLogger("scraper")
MAX_TITLE = 150


@dataclass
class Report:
    added: int = 0
    flagged: int = 0
    duplicates: int = 0
    too_old: int = 0
    errors: list[str] = field(default_factory=list)


def queue_item(db: Database, item: Item, settings: Settings, *, now: datetime,
               report: Report, dry_run: bool = False) -> None:
    url = normalize_url(item.url)
    if item.published and item.published < now - timedelta(hours=settings.max_item_age_hours):
        report.too_old += 1
        return
    if db.has_url(url):
        report.duplicates += 1
        return

    title = clean_text(item.title)[:MAX_TITLE].strip() if item.title else None
    summary = make_summary(item.text, title=title, max_chars=settings.summary_max_chars)
    if not summary and not title:
        return
    caption = build_caption(title=title, summary=summary, source_name=item.source_name,
                            source_url=url, signature=settings.channel_signature)
    reasons = content_filter.check(f"{title or ''}\n{summary}")
    if reasons:
        status = "flagged"
    else:
        status = "approved" if settings.auto_approve else "pending"

    if dry_run:
        log.info("[dry-run] would queue (%s) %s\n%s", status, url, caption)
        report.added += 1
        report.flagged += status == "flagged"
        return

    new_id = db.add_item(source=item.source_name, source_url=url, title=title, summary=summary,
                         caption=caption, status=status, flag_reason="; ".join(reasons) or None,
                         published_at=item.published.isoformat() if item.published else None)
    if new_id is None:
        report.duplicates += 1
    else:
        report.added += 1
        report.flagged += status == "flagged"


def run(settings: Settings, db: Database, sources: list, client: httpx.Client,
        *, dry_run: bool = False) -> Report:
    report = Report()
    robots = Robots(client, settings.http_user_agent)
    now = datetime.now(timezone.utc)
    for src in sources:
        try:
            items = src.fetch(client, robots)
        except SourceError as e:
            report.errors.append(f"{src.name}: {e}")
            log.error("%s: %s", src.name, e)
            continue
        for item in items:
            try:
                queue_item(db, item, settings, now=now, report=report, dry_run=dry_run)
            except ValueError as e:  # e.g. caption too long: skip this item, keep the run going
                report.errors.append(f"{src.name}: {item.url}: {e}")
                log.error("%s: %s: %s", src.name, item.url, e)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="print what would be queued")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    quiet_http_logs()
    settings = load_settings()
    db = Database(settings.db_path)
    try:
        sources = load_sources(settings.sources_file, settings)
    except SourceError as e:
        log.error("%s", e)
        send_alert_sync(settings, f"Scraper config error: {e}")
        return 2

    headers = {"User-Agent": settings.http_user_agent}
    with httpx.Client(headers=headers, timeout=20, follow_redirects=True) as client:
        report = run(settings, db, sources, client, dry_run=args.dry_run)

    log.info("added=%d flagged=%d duplicates=%d too_old=%d errors=%d",
             report.added, report.flagged, report.duplicates, report.too_old, len(report.errors))
    if not args.dry_run:
        db.kv_set("scraper_last_run", now_iso())
        db.kv_set("scraper_last_result", f"added {report.added}, flagged {report.flagged}, "
                                         f"errors {len(report.errors)}")
    if report.errors and not args.dry_run:
        send_alert_sync(settings, "Scraper errors:\n" + "\n".join(report.errors))
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
