"""Admin alerts from scripts that don't run a bot loop (scraper, backup).

Sent through the poster bot. Admins must have pressed /start on it once.
"""
from __future__ import annotations

import logging

import httpx

from .config import Settings

log = logging.getLogger(__name__)


def send_alert_sync(settings: Settings, text: str) -> None:
    if not settings.poster_token:
        log.warning("alert (no POSTER_BOT_TOKEN set): %s", text)
        return
    url = f"https://api.telegram.org/bot{settings.poster_token}/sendMessage"
    for chat in settings.review_chats:
        try:
            httpx.post(url, json={"chat_id": chat, "text": f"⚠️ {text}"[:4000]}, timeout=15)
        except httpx.HTTPError as e:
            # never log the URL: it contains the token
            log.error("could not send alert to %s: %s", chat, type(e).__name__)


def quiet_http_logs() -> None:
    """httpx logs full request URLs at INFO, which would leak bot tokens."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
