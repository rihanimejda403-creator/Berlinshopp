"""Ordering bot: /start. Group access (consent, join requests) is the gatekeeper bot's job,
untouched here. Thin wrappers around order_bot.service."""

from __future__ import annotations

import logging

from src import config
from src.db import repo
from src.order_bot import service

log = logging.getLogger("order_bot")

DRIVER_HELP = (
    "Driver menu\n\n"
    "/online - receive new orders\n"
    "/offline - stop receiving new orders\n"
    "/myorders - your active orders\n\n"
    "When you accept an order you get the exact location and a chat with the customer. "
    "Anything you type here goes to the customer of your current order. "
    "Always check photo ID at handover."
)

ADMIN_HELP = (
    "Admin menu (Ordering bot)\n\n"
    "/orders - open orders\n/order <id> - order details\n/cancelorder <id>\n"
    "/ban <telegram_id> [reason], /unban <telegram_id>\n/members - member counts\n\n"
    "Group access (join requests, consent) is handled by the gatekeeper bot, not here. "
    "To test ordering, use a second account that is already in the group."
)


async def start(update, context) -> None:
    uid = update.effective_user.id
    driver = repo.get_driver(uid)
    is_driver = bool(driver and driver["active"])
    if is_driver:
        repo.set_driver_reachable(uid)          # the driver can now be messaged by this bot

    args = context.args or []
    if args and args[0].startswith("order_") and args[0][6:].isdigit():
        await service.begin_order(context.bot, uid, int(args[0][6:]))
        return
    if is_driver:
        await update.message.reply_text(DRIVER_HELP)
        return
    if uid in config.ADMIN_IDS:
        await update.message.reply_text(ADMIN_HELP)
        return
    await service.send_welcome(context.bot, uid)
