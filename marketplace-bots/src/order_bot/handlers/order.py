"""Ordering bot: customer buttons (quantities, done, confirm, cancel)."""

from __future__ import annotations

from src.order_bot import service


async def noop_cb(update, context) -> None:
    await update.callback_query.answer()


async def qty_cb(update, context) -> None:
    q = update.callback_query
    _, oid, iid, delta = q.data.split(":")
    alert = await service.change_qty(
        context.bot, q.from_user.id, q.message.chat_id, q.message.message_id, int(oid), int(iid), int(delta)
    )
    await q.answer(alert, show_alert=bool(alert))


async def done_cb(update, context) -> None:
    q = update.callback_query
    oid = int(q.data.split(":")[1])
    alert = await service.items_done(context.bot, q.from_user.id, q.message.chat_id, q.message.message_id, oid)
    await q.answer(alert, show_alert=bool(alert))


async def confirm_cb(update, context) -> None:
    q = update.callback_query
    oid = int(q.data.split(":")[1])
    alert = await service.confirm_order(context.bot, q.from_user.id, q.message.chat_id, q.message.message_id, oid)
    await q.answer(alert, show_alert=bool(alert))


async def cancel_cb(update, context) -> None:
    """cx: (draft/picker button) and ccy: (confirmed prompt) both cancel."""
    q = update.callback_query
    oid = int(q.data.split(":")[1])
    alert = await service.cancel_by_customer(context.bot, q.from_user.id, oid, q.message.chat_id, q.message.message_id)
    await q.answer(alert, show_alert=bool(alert))


async def keep_cb(update, context) -> None:
    q = update.callback_query
    await q.answer("Order kept.")
    try:
        await q.message.delete()
    except Exception:
        pass


async def cancel_cmd(update, context) -> None:
    await service.cancel_prompt(context.bot, update.effective_user.id)
