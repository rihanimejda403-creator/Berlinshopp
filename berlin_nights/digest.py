"""Daily status report for the admins, sent by the POSTER bot.

Every day at DIGEST_HOUR (Berlin time) each admin gets one message: what was
posted, what waits for review, new members, menu drops, scraper and backup
health, and a "needs you" list. /digest sends it on demand.

Counts only: no names, usernames or message text (rule 4).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import Bot, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from .common import admin_only
from .config import Settings
from .db import Database

log = logging.getLogger("digest")
BERLIN = ZoneInfo("Europe/Berlin")

SCRAPER_STALE = timedelta(hours=2)    # cron runs every 30 min
BACKUP_STALE = timedelta(hours=36)    # cron runs daily


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _age(iso: str | None, now: datetime) -> timedelta | None:
    if not iso:
        return None
    return now - datetime.fromisoformat(iso)


def _ago(delta: timedelta | None) -> str:
    if delta is None:
        return "never"
    hours = int(delta.total_seconds() // 3600)
    return f"{hours} h ago" if hours else f"{int(delta.total_seconds() // 60)} min ago"


def latest_backup(backup_dir: Path) -> datetime | None:
    files = sorted(backup_dir.glob("berlin_nights-*.db.gz"))
    if not files:
        return None
    return datetime.fromtimestamp(files[-1].stat().st_mtime, tz=timezone.utc)


def build_digest(db: Database, settings: Settings, now: datetime,
                 backup_dir: Path | None = None) -> str:
    since = _iso(now - timedelta(hours=24))
    q = db.queue_counts()
    apps = db.app_counts()
    waiting = q.get("pending", 0) + q.get("flagged", 0)

    posted_24h = db.scalar("SELECT COUNT(*) FROM media_queue WHERE status='posted' AND posted_at>=?", since)
    queued_24h = db.scalar("SELECT COUNT(*) FROM media_queue WHERE created_at>=?", since)
    approved_24h = db.scalar(
        "SELECT COUNT(*) FROM applications WHERE status='approved' AND decided_at>=?", since)
    joined_24h = db.scalar("SELECT COUNT(*) FROM applications WHERE joined_at>=?", since)
    drops_24h = db.scalar("SELECT COUNT(*) FROM group_drops WHERE status='posted' AND posted_at>=?", since)
    drops_failed = db.scalar("SELECT COUNT(*) FROM group_drops WHERE status='failed'")
    drops_next = db.scalar("SELECT COUNT(*) FROM group_drops WHERE status='scheduled'")

    scraper_age = _age(db.kv_get("scraper_last_run"), now)
    scraper_result = db.kv_get("scraper_last_result", "-")
    backup_dir = backup_dir or settings.db_path.parent / "backups"
    last_backup = latest_backup(backup_dir)
    backup_age = now - last_backup if last_backup else None

    local = now.astimezone(BERLIN)
    lines = [
        f"<b>Daily report</b> {local:%a %d %b, %H:%M}",
        "Mode: " + ("DRY RUN (posts go to admins)" if settings.dry_run else "LIVE"),
        "",
        "<b>Channel</b>",
        f"• Posted (24 h): {posted_24h}",
        f"• New in queue (24 h): {queued_24h}",
        f"• Ready to post: {q.get('approved', 0)}  · waiting review: {waiting}"
        f" (flagged {q.get('flagged', 0)})",
        "",
        "<b>Members</b>",
        f"• Approved (24 h): {approved_24h}  · joined (24 h): {joined_24h}",
        f"• Pending review: {apps.get('pending', 0)}  · total approved: {apps.get('approved', 0)}",
        "",
        "<b>Group menu drops</b>",
        f"• Posted (24 h): {drops_24h}  · scheduled: {drops_next}  · failed: {drops_failed}",
        "",
        "<b>System</b>",
        f"• Scraper: {_ago(scraper_age)} ({scraper_result})",
        f"• Backup: {_ago(backup_age)}",
    ]

    todo: list[str] = []
    if waiting:
        todo.append(f"{waiting} channel item(s) to review: /review")
    if apps.get("pending"):
        todo.append(f"{apps['pending']} membership request(s): check the review chat in the gatekeeper bot")
    if not q.get("approved") and not settings.dry_run:
        todo.append("Nothing approved to post: the channel will go quiet")
    if drops_failed:
        todo.append(f"{drops_failed} failed drop(s): /drops in the gatekeeper bot")
    if scraper_age is None or scraper_age > SCRAPER_STALE:
        todo.append("Scraper hasn't run in 2 h: check cron and data/scraper.log")
    if backup_age is None or backup_age > BACKUP_STALE:
        todo.append("No backup in 36 h: check deploy/backup.sh and data/backup.log")
    if "errors 0" not in scraper_result and scraper_result != "-":
        todo.append("Last scraper run had errors: see data/scraper.log")

    lines += ["", "<b>Needs you</b>"] + ([f"• {t}" for t in todo] or ["• Nothing. All good ✅"])
    return "\n".join(lines)


async def send_digest(bot: Bot, settings: Settings, db: Database) -> None:
    text = build_digest(db, settings, datetime.now(timezone.utc))
    for chat in settings.review_chats:
        try:
            await bot.send_message(chat, text, parse_mode=ParseMode.HTML)
        except TelegramError as e:
            log.error("digest to %s failed: %s", chat, e)


async def digest_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_digest(context.bot, context.bot_data["settings"], context.bot_data["db"])


@admin_only
async def cmd_digest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = build_digest(context.bot_data["db"], context.bot_data["settings"], datetime.now(timezone.utc))
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


def digest_time(hour: int) -> time:
    return time(hour=hour, minute=0, tzinfo=BERLIN)


def plain(text: str) -> str:
    return re.sub(r"</?[a-z]+>", "", text)


def main() -> int:
    """Print today's numbers as plain text (used by the chief of staff)."""
    from .config import load_settings
    settings = load_settings()
    print(plain(build_digest(Database(settings.db_path), settings, datetime.now(timezone.utc))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
