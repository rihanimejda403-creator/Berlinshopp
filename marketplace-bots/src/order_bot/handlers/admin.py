"""Ordering bot: admin commands. Non-admins are ignored silently."""

from __future__ import annotations

import functools

from src import config
from src.common import utils
from src.db import repo
from src.order_bot import service


def admin_only(handler):
    @functools.wraps(handler)
    async def wrapper(update, context):
        user = update.effective_user
        if not user or user.id not in config.ADMIN_IDS:
            return None
        return await handler(update, context)

    return wrapper


def _int_arg(context):
    args = context.args or []
    return int(args[0]) if args and args[0].lstrip("-").isdigit() else None


@admin_only
async def orders_cmd(update, context) -> None:
    orders = repo.list_open_orders()
    if not orders:
        await update.message.reply_text("No open orders.")
        return
    await update.message.reply_text("\n".join(service.format_order_line(o) for o in orders))


@admin_only
async def order_cmd(update, context) -> None:
    oid = _int_arg(context)
    order = repo.get_order(oid) if oid is not None else None
    if order is None:
        await update.message.reply_text("Usage: /order <id>")
        return
    lines = [service.format_order_line(order), "", service.items_text(oid)]
    if order["location_lat"] is not None:
        lines.append(f"Location: {order['location_lat']:.5f}, {order['location_lon']:.5f}")
    if order["location_note"]:
        lines.append(f"Note: {order['location_note']}")
    if order["cleaned_at"]:
        lines.append(f"(personal data removed {order['cleaned_at']})")
    await update.message.reply_text("\n".join(lines))


@admin_only
async def cancelorder_cmd(update, context) -> None:
    oid = _int_arg(context)
    if oid is None:
        await update.message.reply_text("Usage: /cancelorder <id>")
        return
    await update.message.reply_text(await service.admin_cancel_order(context.bot, oid))


@admin_only
async def ban_cmd(update, context) -> None:
    uid = _int_arg(context)
    if uid is None:
        await update.message.reply_text("Usage: /ban <telegram_id> [reason]")
        return
    reason = " ".join((context.args or [])[1:])[:100]
    await update.message.reply_text(await service.ban_user(context.bot, uid, reason))


@admin_only
async def unban_cmd(update, context) -> None:
    uid = _int_arg(context)
    if uid is None:
        await update.message.reply_text("Usage: /unban <telegram_id>")
        return
    await update.message.reply_text(await service.unban_user(context.bot, uid))


@admin_only
async def members_cmd(update, context) -> None:
    counts = repo.count_members()
    if not counts:
        await update.message.reply_text("No members yet.")
        return
    await update.message.reply_text("\n".join(f"{status}: {n}" for status, n in sorted(counts.items())))
