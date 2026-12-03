"""Ordering bot: private messages that are not commands.
They are either the location step of an order or part of the customer <-> driver relay."""

from __future__ import annotations

from src.db import repo
from src.order_bot import service

HINT = "No open order. To order, tap Order under a menu post in the group."


async def on_text(update, context) -> None:
    uid = update.effective_user.id
    text = update.message.text
    if await service.receive_location(context.bot, uid, None, None, text):
        return
    if await service.relay_text(context.bot, uid, text):
        return
    await update.message.reply_text(HINT)


async def on_photo(update, context) -> None:
    uid = update.effective_user.id
    file_id = update.message.photo[-1].file_id
    if await service.relay_photo(context.bot, uid, file_id):
        return
    await update.message.reply_text(HINT)


async def on_location(update, context) -> None:
    uid = update.effective_user.id
    loc = update.message.location
    if await service.receive_location(context.bot, uid, loc.latitude, loc.longitude, None):
        return
    if await service.relay_location(context.bot, uid, loc.latitude, loc.longitude):
        return
    if repo.driver_target_order(uid):
        await update.message.reply_text("Driver locations are not shared with customers.")
        return
    await update.message.reply_text(HINT)
