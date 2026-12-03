"""Ordering bot: driver commands and buttons."""

from __future__ import annotations

from src.db import repo
from src.order_bot import service, states


def _active_driver(uid):
    d = repo.get_driver(uid)
    return d if d and d["active"] else None


async def online_cmd(update, context) -> None:
    uid = update.effective_user.id
    if not _active_driver(uid):
        await update.message.reply_text("You are not registered as a driver. Ask an admin to add you.")
        return
    repo.set_driver_reachable(uid)
    repo.set_driver_status(uid, "online")
    await update.message.reply_text("You are online. New orders for your menus are offered to you here.")


async def offline_cmd(update, context) -> None:
    uid = update.effective_user.id
    if not _active_driver(uid):
        await update.message.reply_text("You are not registered as a driver.")
        return
    repo.set_driver_status(uid, "offline")
    await update.message.reply_text("You are offline. Running orders continue, no new ones are offered.")


async def myorders_cmd(update, context) -> None:
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    uid = update.effective_user.id
    orders = repo.relay_orders_for_driver(uid)
    if not orders:
        await update.message.reply_text("No active orders.")
        return
    current = repo.driver_target_order(uid)
    for o in orders:
        mark = " (your messages go here)" if current and current["id"] == o["id"] else ""
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(f"Chat with order #{o['id']}", callback_data=f"fc:{o['id']}")]])
        await update.message.reply_text(f"Order #{o['id']} - {o['status']}{mark}", reply_markup=kb)


async def accept_cb(update, context) -> None:
    q = update.callback_query
    alert = await service.accept_offer(context.bot, q.from_user.id, int(q.data.split(":")[1]))
    await q.answer(alert, show_alert=bool(alert))


async def decline_cb(update, context) -> None:
    q = update.callback_query
    alert = await service.decline_offer(context.bot, q.from_user.id, int(q.data.split(":")[1]))
    await q.answer(alert, show_alert=bool(alert))


async def status_cb(update, context) -> None:
    q = update.callback_query
    _, oid, action = q.data.split(":")
    alert = await service.driver_action(context.bot, q.from_user.id, int(oid), action)
    await q.answer(alert, show_alert=bool(alert))


async def idok_cb(update, context) -> None:
    q = update.callback_query
    alert = await service.confirm_delivered(context.bot, q.from_user.id, int(q.data.split(":")[1]))
    await q.answer(alert, show_alert=bool(alert))
    if not alert:
        try:
            await q.edit_message_text("Delivered. The order is closed.")
        except Exception:
            pass


async def idno_cb(update, context) -> None:
    q = update.callback_query
    await q.answer()
    try:
        await q.edit_message_text(
            "OK. Do not hand over the order without a valid ID. Use Cancel on the order card if the check fails."
        )
    except Exception:
        pass


def _own_live_order(uid: int, oid: int):
    o = repo.get_order(oid)
    return o if o and o["driver_id"] == uid and o["status"] in states.RELAY else None


async def cancel_menu_cb(update, context) -> None:
    q = update.callback_query
    oid = int(q.data.split(":")[1])
    if not _own_live_order(q.from_user.id, oid):
        await q.answer("This order cannot be cancelled now.", show_alert=True)
        return
    await q.answer()
    try:
        await q.edit_message_reply_markup(reply_markup=service.cancel_reason_markup(oid))
    except Exception:
        pass


async def cancel_reason_cb(update, context) -> None:
    q = update.callback_query
    _, oid, code = q.data.split(":")
    alert = await service.driver_cancel(context.bot, q.from_user.id, int(oid), code)
    await q.answer(alert or "Order cancelled.", show_alert=bool(alert))


async def back_cb(update, context) -> None:
    q = update.callback_query
    oid = int(q.data.split(":")[1])
    await q.answer()
    if _own_live_order(q.from_user.id, oid):
        await service.refresh_driver_card(context.bot, oid)


async def focus_cb(update, context) -> None:
    q = update.callback_query
    oid = int(q.data.split(":")[1])
    if not _own_live_order(q.from_user.id, oid):
        await q.answer("This order is no longer active.", show_alert=True)
        return
    repo.set_focus(q.from_user.id, oid)
    await q.answer(f"Your messages now go to order #{oid}.")
