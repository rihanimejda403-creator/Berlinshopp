from __future__ import annotations

import logging

from src.db import repo

log = logging.getLogger("menu_bot")


async def heartbeat_job(context) -> None:
    try:
        repo.beat("menu_bot")
    except Exception:
        log.exception("Heartbeat write failed")
