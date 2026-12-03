from __future__ import annotations

import logging

from src.menu_bot import service

log = logging.getLogger("menu_bot")


async def menu_drop_job(context) -> None:
    try:
        result = await service.run_drop(context.bot)
        log.info("Menu drop: %s", result)
    except Exception:
        log.exception("Menu drop tick failed")
