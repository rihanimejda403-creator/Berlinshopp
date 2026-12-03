"""Ordering bot scheduled jobs. Each catches its own errors so one failure never stops the schedule."""

from __future__ import annotations

import logging

from src import config
from src.common.notify import notify_admins
from src.db import repo
from src.order_bot import service

log = logging.getLogger("order_bot")

MENU_BOT_NAME = "menu_bot"


async def heartbeat_job(context) -> None:
    try:
        repo.beat("order_bot")
        # Alert once if the Menu Drop bot goes silent (only after it has been seen at least once).
        age = repo.heartbeat_age(MENU_BOT_NAME)
        if age is None:
            return
        if age > config.HEARTBEAT_STALE_SEC:
            if repo.kv_get("alert:menu_bot_down") is None:
                repo.kv_set("alert:menu_bot_down", "1")
                await notify_admins(context.bot, "The Menu Drop bot looks offline. No new menus are posted. Running orders continue.")
        elif repo.kv_get("alert:menu_bot_down") is not None:
            repo.kv_del("alert:menu_bot_down")
            await notify_admins(context.bot, "The Menu Drop bot is back.")
    except Exception:
        log.exception("Heartbeat job failed")


async def offer_timeout_job(context) -> None:
    try:
        await service.process_offer_timeouts(context.bot)
    except Exception:
        log.exception("Offer timeout job failed")


async def cleanup_job(context) -> None:
    try:
        stats = await service.run_cleanup(context.bot)
        if any(stats.values()):
            log.info("Cleanup: %s", stats)
    except Exception:
        log.exception("Cleanup job failed")
