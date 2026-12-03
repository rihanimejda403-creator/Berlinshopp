"""Alerts to the admins. Never raises: an unreachable admin must not break a job."""

import logging

from src import config

log = logging.getLogger("notify")


async def notify_admins(bot, text: str) -> int:
    """Send text to every admin. Returns how many were reached.
    Admins must have pressed /start on this bot once, or Telegram blocks the message."""
    sent = 0
    for admin_id in sorted(config.ADMIN_IDS):
        try:
            await bot.send_message(admin_id, text)
            sent += 1
        except Exception:
            log.warning("Could not reach admin %s (did they press /start on this bot?)", admin_id)
    return sent
