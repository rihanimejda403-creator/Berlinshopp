"""Bits shared by both bots."""
from __future__ import annotations

import logging
from functools import wraps

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import ContextTypes

from .alerts import quiet_http_logs


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    quiet_http_logs()


def admin_only(fn):
    """Command works only for ADMIN_IDS, and only in a private chat with the bot."""
    @wraps(fn)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user, chat = update.effective_user, update.effective_chat
        settings = context.bot_data["settings"]
        if not user or user.id not in settings.admin_ids or chat.type != ChatType.PRIVATE:
            return None
        return await fn(update, context)
    return wrapper


def int_arg(context: ContextTypes.DEFAULT_TYPE, index: int = 0) -> int | None:
    try:
        return int(context.args[index])
    except (IndexError, ValueError, TypeError):
        return None
