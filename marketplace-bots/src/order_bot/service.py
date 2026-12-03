"""Ordering bot logic: access, orders, driver offers, relay chat, spot photo, cleanup.

Handlers in order_bot/handlers/ are thin wrappers that call these functions with the
Telegram bot object, so the same code runs in tests with a fake bot. Rules enforced here:
  - customer username and phone are never passed to a driver (relay only);
  - the driver sees the approximate area first, the exact location only after accepting;
  - "delivered" needs the ID-check confirmation and the arrived state;
  - location, address notes and spot photos are deleted after the retention window.
Relay message contents are never logged.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Markup

from src import config
from src.common import utils
from src.common.notify import notify_admins
from src.db import repo
from src.order_bot import states

log = logging.getLogger("order_bot")

GROUP_STATUSES = {"creator", "administrator", "member"}
DRAFT_MAX_AGE_HOURS = 2

CONSENT_TEXT = (
    "This is a private group for adults (18+) with delivery.\n\n"
    "How it works:\n"
    "- Tap I agree to get a join link. An admin approves every request.\n"
    "- You order here in this chat, with the Order button under a menu post in the group.\n"
    "- Payment is cash on delivery. Your photo ID is checked at handover. No valid ID, no delivery.\n\n"
    "What we keep: your Telegram ID, the time you agreed, and your orders. Your location and any photo you "
    "send for the handover are deleted {hours} hours after the order closes. Drivers never see your username "
    "or number: messages go through this bot.\n\n"
    "By tapping I agree you confirm that you are 18 or older."
)

LOCATION_PROMPT = (
    "Send the delivery location: tap the paperclip, choose Location, or type the address or meeting point. "
    "Only the driver who accepts your order sees it, and it is deleted after delivery."
)

SPOT_PROMPT = (
    "Please send a photo of the handover spot (the entrance, door or a landmark) so your driver can find you. "
    "Have your photo ID ready: it is checked at handover and there is no delivery without it."
)

ID_REMINDER = (
    "Check the buyer's photo ID. Do not hand over if the buyer is under 18, has no ID, "
    "or the ID does not match. Use Cancel if the check fails."
)

CANCEL_REASONS = {
    "un": ("Customer unreachable", "Your driver could not reach you, so the order was cancelled."),
    "lc": ("Cannot find the location", "Your driver could not find the location, so the order was cancelled."),
    "id": ("No valid ID", "The photo ID check could not be completed, so the order was cancelled."),
    "ot": ("Other", "Your driver had to cancel the order."),
}

STATUS_LABEL = {
    states.ACCEPTED: "accepted",
    states.SPOT_PHOTO_REQUESTED: "waiting for the spot photo",
    states.PHOTO_RECEIVED: "spot photo received",
    states.ON_THE_WAY: "on the way",
    states.ARRIVED: "arrived",
    states.DELIVERED: "delivered",
    states.CANCELLED: "cancelled",
    states.EXPIRED: "expired",
    states.FAILED: "failed",
}


# ===================================================================== helpers

def _kb(rows):
    return Markup(rows)


def _minutes(seconds: int) -> int:
    return max(1, round(seconds / 60))


def items_text(order_id: int) -> str:
    lines = [
        f"{l['quantity']} x {l['name']}: {utils.money(l['quantity'] * l['price_cents'])}"
        for l in repo.order_lines(order_id)
    ]
    return "\n".join(lines)


async def _try(coro):
    """Run a Telegram call that may fail harmlessly (message deleted, user blocked the bot)."""
    try:
        return await coro
    except Exception:
        log.debug("Telegram call failed", exc_info=True)
        return None


async def is_group_member(bot, uid: int) -> bool:
    try:
        member = await bot.get_chat_member(config.MARKET_CHAT_ID, uid)
    except Exception:
        log.info("get_chat_member failed for %s", uid)
        return False
    status = getattr(member, "status", "")
    if status in GROUP_STATUSES:
        return True
    return status == "restricted" and bool(getattr(member, "is_member", False))


# ===================================================================== access

async def send_welcome(bot, uid: int) -> None:
    if repo.is_banned(uid):
        await bot.send_message(uid, "Access is not available.")
        return
    if await is_group_member(bot, uid):
        await bot.send_message(uid, "You are in the group. To order, tap Order under a menu post there.")
        return
    await bot.send_message(
        uid,
        CONSENT_TEXT.format(hours=config.CLEANUP_AFTER_HOURS),
        reply_markup=_kb([[Btn("I agree", callback_data="consent_yes")]]),
    )


async def issue_invite(bot, uid: int) -> None:
    """After consent: a join-request link. Nobody enters without admin approval."""
    if repo.is_banned(uid):
        await bot.send_message(uid, "Access is not available.")
        return
    repo.upsert_member_consent(uid)
    expire = utils.now_utc() + timedelta(minutes=config.INVITE_TTL_MIN)
    link = await bot.create_chat_invite_link(
        chat_id=config.MARKET_CHAT_ID, expire_date=expire, creates_join_request=True, name=f"u{uid}"
    )
    await bot.send_message(
        uid,
        f"Your join link (valid {config.INVITE_TTL_MIN} minutes):\n{link.invite_link}\n\n"
        "Tap it and send the join request. An admin approves it, then you can order here. "
        "Do not share the link.",
    )


async def on_join_request(bot, user_id: int, full_name: str, username: str | None) -> None:
    if repo.is_banned(user_id):
        await _try(bot.decline_chat_join_request(config.MARKET_CHAT_ID, user_id))
        return
    member = repo.get_member(user_id)
    consent = "consent recorded" if member and member["consented_at"] else "NO consent on record (the link may have leaked)"
    repo.touch_member_pending(user_id)
    text = f"Join request\n{full_name} (@{username or '-'})\nID: {user_id}\n{consent}"
    kb = _kb([[Btn("Approve", callback_data=f"jr_ok:{user_id}"), Btn("Decline", callback_data=f"jr_no:{user_id}")]])
    reached = 0
    for admin_id in sorted(config.ADMIN_IDS):
        if await _try(bot.send_message(admin_id, text, reply_markup=kb)) is not None:
            reached += 1
    if not reached:
        log.warning("Join request from %s could not be forwarded to any admin", user_id)


async def decide_join(bot, admin_id: int, user_id: int, approve: bool) -> str:
    if admin_id not in config.ADMIN_IDS:
        return "Not allowed."
    try:
        if approve:
            await bot.approve_chat_join_request(config.MARKET_CHAT_ID, user_id)
        else:
            await bot.decline_chat_join_request(config.MARKET_CHAT_ID, user_id)
    except Exception:
        log.warning("Join request for %s could not be processed", user_id)
        return "Could not process: the request expired or was already handled."
    if approve:
        repo.set_member_status(user_id, "approved")
        await _try(bot.send_message(user_id, "You are approved. Tap Order under a menu post in the group to order."))
        return "Approved."
    repo.set_member_status(user_id, "declined")
    await _try(bot.send_message(user_id, "Your request was not accepted."))
    return "Declined."


# ===================================================================== customer order flow

def render_picker(order_id: int):
    order = repo.get_order(order_id)
    menu = repo.get_menu(order["menu_id"])
    rows = repo.picker_rows(order_id)
    total = sum(r["qty"] * r["price_cents"] for r in rows)
    lines = [f"Order #{order_id}: {menu['title']}", "Pick quantities with + and -, then tap Done.", ""]
    lines += [f"{r['name']}: {utils.money(r['price_cents'])} x {r['qty']}" for r in rows]
    lines += ["", f"Total: {utils.money(total)} (cash on delivery)"]
    buttons = [
        [
            Btn("-", callback_data=f"q:{order_id}:{r['item_id']}:-1"),
            Btn(f"{r['name'][:18]} x{r['qty']}", callback_data="noop"),
            Btn("+", callback_data=f"q:{order_id}:{r['item_id']}:1"),
        ]
        for r in rows
    ]
    buttons.append([Btn("Done", callback_data=f"qd:{order_id}"), Btn("Cancel order", callback_data=f"cx:{order_id}")])
    return "\n".join(lines), _kb(buttons)


async def begin_order(bot, uid: int, post_id: int) -> None:
    """Customer tapped Order under a post (deep link start=order_<post_id>)."""
    if repo.is_banned(uid):
        await bot.send_message(uid, "Ordering is not available.")
        return
    if not await is_group_member(bot, uid):
        await bot.send_message(uid, "Only group members can order. Send /start to ask for access.")
        return
    repo.ensure_member(uid)

    post = repo.get_post(post_id)
    if post is None or post["closed_at"] is not None:
        await bot.send_message(uid, "This menu is closed. Order from the newest post in the group.")
        return
    menu = repo.get_menu(post["menu_id"])
    if not (repo.driver_available(menu["driver_id"]) or repo.driver_available(menu["backup_driver_id"])):
        await bot.send_message(uid, "No driver is online for this menu right now. Try the next drop.")
        return
    since = utils.to_s(utils.now_utc() - timedelta(hours=1))
    if repo.recent_customer_cancels(uid, since) >= config.MAX_CANCELS_PER_HOUR:
        await bot.send_message(uid, "Too many cancelled orders in the last hour. Please try again later.")
        return

    kind, order = repo.create_or_get_draft(post_id, uid)
    if kind == "closed":
        await bot.send_message(uid, "This menu is closed. Order from the newest post in the group.")
        return
    if kind == "busy":
        await bot.send_message(
            uid, f"You already have an open order (#{order['id']}, {order['status']}). Send /cancel to cancel it first."
        )
        return
    text, markup = render_picker(order["id"])
    await bot.send_message(uid, text, reply_markup=markup)


def _own_draft(order, uid: int, stage: str | None = None) -> bool:
    return bool(
        order and order["customer_id"] == uid and order["status"] == states.DRAFT
        and (stage is None or order["draft_stage"] == stage)
    )


async def change_qty(bot, uid, chat_id, message_id, order_id, item_id, delta) -> str | None:
    """Returns an alert text for the user, or None."""
    if delta not in (-1, 1) or not _own_draft(repo.get_order(order_id), uid, "items"):
        return "This order can no longer be edited."
    if repo.bump_item_qty(order_id, item_id, delta) is None:
        return "That item is no longer on the menu. Open the order again from the newest post."
    text, markup = render_picker(order_id)
    await _try(bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, reply_markup=markup))
    return None


async def items_done(bot, uid, chat_id, message_id, order_id) -> str | None:
    if not _own_draft(repo.get_order(order_id), uid, "items"):
        return "This order can no longer be edited."
    total = repo.order_total(order_id)
    if total <= 0:
        return "Pick at least one item first."
    if not repo.set_draft_stage(order_id, "items", "location"):
        return "This order can no longer be edited."
    text = f"Order #{order_id}\n{items_text(order_id)}\nTotal: {utils.money(total)} (cash on delivery)"
    await _try(bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, reply_markup=None))
    await bot.send_message(uid, LOCATION_PROMPT)
    return None


async def receive_location(bot, uid: int, lat, lon, text) -> bool:
    """A location or text from a customer who is at the location step. False if not at that step."""
    order = repo.draft_for_customer(uid)
    if not order or order["draft_stage"] != "location":
        return False
    note = (text or "").strip()[:300] or None
    if lat is None and not note:
        await bot.send_message(uid, "Please send a location or type the address.")
        return True
    if not repo.save_location(order["id"], lat, lon, note):
        return False
    where = "shared location" + (f" and note: {note}" if note else "") if lat is not None else f"note: {note}"
    summary = (
        f"Check your order #{order['id']}\n{items_text(order['id'])}\n"
        f"Total: {utils.money(repo.order_total(order['id']))} (cash on delivery)\n"
        f"Delivery: {where}\n\nSend it to the driver?"
    )
    kb = _kb([[Btn("Confirm order", callback_data=f"cf:{order['id']}"), Btn("Cancel", callback_data=f"cx:{order['id']}")]])
    await bot.send_message(uid, summary, reply_markup=kb)
    return True


async def confirm_order(bot, uid, chat_id, message_id, order_id) -> str | None:
    order = repo.get_order(order_id)
    if not _own_draft(order, uid, "confirm"):
        return "This order cannot be confirmed any more."
    menu = repo.get_menu(order["menu_id"])
    if not (repo.driver_available(menu["driver_id"]) or repo.driver_available(menu["backup_driver_id"])):
        return "No driver is online for this menu right now. Try the next drop."
    submitted = repo.submit_order(order_id, uid)
    if submitted is None:
        return "This order cannot be confirmed any more."
    await _try(bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None))
    await bot.send_message(
        uid,
        f"Order #{order_id} sent. Waiting for a driver to accept (up to {_minutes(config.OFFER_TIMEOUT_SEC)} min per driver). "
        "Send /cancel to cancel.",
    )
    await dispatch_offer(bot, order_id)
    return None


async def cancel_prompt(bot, uid: int) -> None:
    order = repo.open_order_for_customer(uid)
    if order is None:
        await bot.send_message(uid, "You have no open order.")
        return
    if order["status"] not in states.CUSTOMER_CANCEL:
        await bot.send_message(uid, "This order can no longer be cancelled here. Talk to your driver.")
        return
    kb = _kb([[Btn("Yes, cancel it", callback_data=f"ccy:{order['id']}"), Btn("Keep it", callback_data=f"ccn:{order['id']}")]])
    await bot.send_message(uid, f"Cancel order #{order['id']}?", reply_markup=kb)


async def cancel_by_customer(bot, uid, order_id, chat_id=None, message_id=None) -> str | None:
    order = repo.get_order(order_id)
    if order is None or order["customer_id"] != uid:
        return "Order not found."
    if order["status"] not in states.CUSTOMER_CANCEL:
        return "This order can no longer be cancelled."
    row = repo.transition(
        order_id, states.CANCELLED, f"customer:{uid}", "customer_cancelled", expected_from=tuple(states.CUSTOMER_CANCEL)
    )
    if row is None:
        return "This order can no longer be cancelled."
    if chat_id is not None and message_id is not None:
        await _try(bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None))
    await bot.send_message(uid, f"Order #{order_id} cancelled.")
    await _tell_driver_cancelled(bot, order, "The customer cancelled")
    return None


async def _tell_driver_cancelled(bot, order, who: str) -> None:
    driver_id = order["driver_id"]
    if not driver_id:
        return
    if order["status"] == states.OFFERED:
        await _close_offer_message(bot, order, f"Order #{order['id']}: {who.lower()}.")
    elif order["status"] in states.RELAY:
        await _try(bot.send_message(driver_id, f"Order #{order['id']} was cancelled. {who}."))
        await refresh_driver_card(bot, order["id"])


# ===================================================================== driver offers

def offer_text(order) -> str:
    return (
        f"New order #{order['id']}\nArea: {order['area_label']}\n\n{items_text(order['id'])}\n\n"
        f"Total: {utils.money(order['total_cents'])} (cash on delivery)\n"
        "The exact location is shown after you accept. Check photo ID at handover.\n"
        f"Please answer within {_minutes(config.OFFER_TIMEOUT_SEC)} min."
    )


def offer_markup(order_id: int):
    return _kb([[Btn("Accept", callback_data=f"ac:{order_id}"), Btn("Decline", callback_data=f"dc:{order_id}")]])


async def _close_offer_message(bot, order, text: str) -> None:
    if order["driver_id"] and order["offer_msg_id"]:
        await _try(bot.edit_message_text(
            chat_id=order["driver_id"], message_id=order["offer_msg_id"], text=text, reply_markup=None
        ))


async def dispatch_offer(bot, order_id: int, reason: str = "no_driver") -> None:
    """Offer a submitted order to the primary driver; after a timeout or decline, to the backup;
    when nobody is left, end the order and tell the customer."""
    order = repo.get_order(order_id)
    if order is None or order["status"] not in (states.SUBMITTED, states.OFFERED):
        return
    menu = repo.get_menu(order["menu_id"])
    candidates = [("primary", menu["driver_id"]), ("backup", menu["backup_driver_id"])]
    tried: set[int] = set()
    if order["status"] == states.OFFERED:
        tried.add(order["driver_id"])
        candidates = [c for c in candidates if c[0] == "backup"] if order["offered_to"] == "primary" else []

    for label, driver_id in candidates:
        if driver_id is None or driver_id in tried or not repo.driver_available(driver_id):
            continue
        expires = utils.to_s(utils.now_utc() + timedelta(seconds=config.OFFER_TIMEOUT_SEC))
        updated = repo.offer_order(order_id, driver_id, label, expires)
        if updated is None:      # accepted, cancelled or otherwise changed in the meantime
            return
        msg = await _try(bot.send_message(driver_id, offer_text(updated), reply_markup=offer_markup(order_id)))
        if msg is None:          # driver blocked the bot: try the next one
            tried.add(driver_id)
            continue
        repo.set_order_fields(order_id, offer_msg_id=msg.message_id)
        return

    final = states.EXPIRED if reason in ("offer_timeout", "all_declined") else states.FAILED
    row = repo.transition(order_id, final, "system", reason, expected_from=(states.SUBMITTED, states.OFFERED))
    if row is None:
        return
    messages = {
        "offer_timeout": "No driver accepted in time, so the order expired. Please try again at the next drop.",
        "all_declined": "No driver could take your order. Please try again at the next drop.",
    }
    await _try(bot.send_message(order["customer_id"], messages.get(reason, "No driver is available right now. Your order was cancelled.")))
    if reason == "no_driver":
        await notify_admins(bot, f"Order #{order_id} could not be dispatched: no driver is available.")


async def process_offer_timeouts(bot) -> None:
    now = utils.now_s()
    for o in repo.expired_offers(now):
        fresh = repo.get_order(o["id"])
        if fresh is None or fresh["status"] != states.OFFERED or (fresh["offer_expires_at"] or "9") > now:
            continue
        await _close_offer_message(bot, fresh, f"Order #{fresh['id']}: the offer expired.")
        await dispatch_offer(bot, fresh["id"], reason="offer_timeout")


async def decline_offer(bot, driver_id: int, order_id: int) -> str | None:
    order = repo.get_order(order_id)
    if order is None or order["status"] != states.OFFERED or order["driver_id"] != driver_id:
        return "This offer is no longer available."
    await _close_offer_message(bot, order, f"You declined order #{order_id}.")
    await dispatch_offer(bot, order_id, reason="all_declined")
    return None


# ===================================================================== accept, driver card, delivery

def render_driver_card(order):
    status = order["status"]
    lines = [f"Order #{order['id']} - {STATUS_LABEL.get(status, status)}", "", items_text(order["id"]),
             f"Total: {utils.money(order['total_cents'])} (cash on delivery)"]
    if order["location_note"]:
        lines.append(f"Address / note from the customer: {order['location_note']}")
    if order["location_lat"] is not None:
        lines.append("The location pin is above in this chat.")
    if status in states.RELAY:
        lines += ["", ID_REMINDER]
    rows = []
    if status in (states.ACCEPTED, states.SPOT_PHOTO_REQUESTED, states.PHOTO_RECEIVED):
        rows.append([Btn("On my way", callback_data=f"st:{order['id']}:ow")])
    elif status == states.ON_THE_WAY:
        rows.append([Btn("Arrived", callback_data=f"st:{order['id']}:ar")])
    elif status == states.ARRIVED:
        rows.append([Btn("Delivered (ID checked)", callback_data=f"st:{order['id']}:dl")])
    if status in states.RELAY:
        rows.append([Btn("Cancel order", callback_data=f"cn:{order['id']}")])
    return "\n".join(lines), (_kb(rows) if rows else None)


async def refresh_driver_card(bot, order_id: int) -> None:
    order = repo.get_order(order_id)
    if order is None or not order["note_msg_id"] or not order["driver_id"]:
        return
    text, markup = render_driver_card(order)
    await _try(bot.edit_message_text(
        chat_id=order["driver_id"], message_id=order["note_msg_id"], text=text, reply_markup=markup
    ))


async def accept_offer(bot, driver_id: int, order_id: int) -> str | None:
    row = repo.transition(
        order_id, states.ACCEPTED, f"driver:{driver_id}", expected_from=states.OFFERED, expected_driver=driver_id
    )
    if row is None:
        return "This offer is no longer available."
    repo.set_focus(driver_id, order_id)
    await _try(bot.edit_message_text(
        chat_id=driver_id, message_id=row["offer_msg_id"], text=f"You accepted order #{order_id}.", reply_markup=None
    ))

    # The exact location goes to the accepted driver only.
    loc_msg = None
    if row["location_lat"] is not None:
        loc_msg = await _try(bot.send_location(driver_id, row["location_lat"], row["location_lon"]))
    row = repo.transition(order_id, states.SPOT_PHOTO_REQUESTED, "system", expected_from=states.ACCEPTED)
    text, markup = render_driver_card(row)
    card = await bot.send_message(driver_id, text, reply_markup=markup)
    repo.set_order_fields(
        order_id, note_msg_id=card.message_id, loc_msg_id=loc_msg.message_id if loc_msg else None
    )

    await _try(bot.send_message(
        row["customer_id"],
        f"Your order #{order_id} was accepted. You can write to your driver here: messages are passed on "
        "without sharing your username or number.",
    ))
    await _try(bot.send_message(row["customer_id"], SPOT_PROMPT))
    return None


async def driver_action(bot, driver_id: int, order_id: int, action: str) -> str | None:
    order = repo.get_order(order_id)
    if order is None or order["driver_id"] != driver_id:
        return "This is not your order."
    if action == "dl":
        if order["status"] != states.ARRIVED:
            return "Press Arrived first."
        kb = _kb([[Btn("Yes, ID checked, cash received", callback_data=f"idok:{order_id}"),
                   Btn("No", callback_data=f"idno:{order_id}")]])
        await bot.send_message(driver_id, f"Order #{order_id}: did you check the buyer's photo ID and receive the cash?",
                               reply_markup=kb)
        return None
    steps = {
        "ow": (states.ON_THE_WAY, (states.SPOT_PHOTO_REQUESTED, states.PHOTO_RECEIVED), "Your driver is on the way."),
        "ar": (states.ARRIVED, (states.ON_THE_WAY,), "Your driver has arrived. Have your photo ID ready."),
    }
    if action not in steps:
        return "Unknown action."
    to, allowed_from, customer_text = steps[action]
    row = repo.transition(order_id, to, f"driver:{driver_id}", expected_from=allowed_from, expected_driver=driver_id)
    if row is None:
        return "That is not possible right now."
    await _try(bot.send_message(row["customer_id"], customer_text))
    await refresh_driver_card(bot, order_id)
    return None


async def confirm_delivered(bot, driver_id: int, order_id: int) -> str | None:
    row = repo.transition(
        order_id, states.DELIVERED, f"driver:{driver_id}", "id_checked", expected_from=states.ARRIVED, expected_driver=driver_id
    )
    if row is None:
        return "Press Arrived first, or this order is already closed."
    await _try(bot.send_message(row["customer_id"], f"Order #{order_id} delivered. Thank you!"))
    await refresh_driver_card(bot, order_id)
    return None


def cancel_reason_markup(order_id: int):
    rows = [[Btn(label, callback_data=f"cr:{order_id}:{code}")] for code, (label, _) in CANCEL_REASONS.items()]
    rows.append([Btn("Back", callback_data=f"cb:{order_id}")])
    return _kb(rows)


async def driver_cancel(bot, driver_id: int, order_id: int, code: str) -> str | None:
    if code not in CANCEL_REASONS:
        return "Unknown reason."
    row = repo.transition(
        order_id, states.CANCELLED, f"driver:{driver_id}", f"driver_{code}",
        expected_from=tuple(states.DRIVER_CANCEL), expected_driver=driver_id,
    )
    if row is None:
        return "This order cannot be cancelled now."
    label, customer_text = CANCEL_REASONS[code]
    await _try(bot.send_message(row["customer_id"], customer_text))
    await refresh_driver_card(bot, order_id)
    await notify_admins(bot, f"Order #{order_id} cancelled by the driver. Reason: {label}.")
    return None


# ===================================================================== relay chat

async def relay_text(bot, uid: int, text: str) -> bool:
    """Pass a text message between customer and driver. Contents are never logged."""
    order = repo.relay_order_for_customer(uid)
    if order:
        await bot.send_message(order["driver_id"], f"Customer (order #{order['id']}): {text}")
        return True
    order = repo.driver_target_order(uid)
    if order:
        await bot.send_message(order["customer_id"], f"Driver (order #{order['id']}): {text}")
        return True
    return False


async def relay_photo(bot, uid: int, file_id: str) -> bool:
    order = repo.relay_order_for_customer(uid)
    if order:
        oid = order["id"]
        if order["status"] == states.SPOT_PHOTO_REQUESTED:
            sent = await bot.send_photo(
                order["driver_id"], file_id,
                caption=f"Order #{oid}: photo of the handover spot. {ID_REMINDER}",
            )
            row = repo.transition(
                oid, states.PHOTO_RECEIVED, f"customer:{uid}", expected_from=states.SPOT_PHOTO_REQUESTED,
                fields={"spot_photo_file_id": file_id, "spot_msg_id": sent.message_id},
            )
            if row:
                await refresh_driver_card(bot, oid)
                await _try(bot.send_message(uid, "Photo received and passed to your driver."))
            return True
        await bot.send_photo(order["driver_id"], file_id, caption=f"Customer (order #{oid})")
        return True
    order = repo.driver_target_order(uid)
    if order:
        await bot.send_photo(order["customer_id"], file_id, caption=f"Driver (order #{order['id']})")
        return True
    return False


async def relay_location(bot, uid: int, lat: float, lon: float) -> bool:
    """Only the customer's location is passed on (to the driver). Drivers' locations are not shared."""
    order = repo.relay_order_for_customer(uid)
    if not order:
        return False
    await bot.send_location(order["driver_id"], lat, lon)
    return True


# ===================================================================== admin actions

async def admin_cancel_order(bot, order_id: int) -> str:
    order = repo.get_order(order_id)
    if order is None:
        return "Order not found."
    row = repo.transition(order_id, states.CANCELLED, "admin", "admin_cancelled")
    if row is None:
        return "Order is already closed."
    await _try(bot.send_message(order["customer_id"], f"Order #{order_id} was cancelled by an admin."))
    await _tell_driver_cancelled(bot, order, "An admin cancelled it")
    return f"Order #{order_id} cancelled."


async def ban_user(bot, uid: int, reason: str = "") -> str:
    repo.ban(uid, reason)
    open_order = repo.open_order_for_customer(uid)
    if open_order:
        await admin_cancel_order(bot, open_order["id"])
    await _try(bot.ban_chat_member(config.MARKET_CHAT_ID, uid))
    return f"User {uid} banned and removed from the group."


async def unban_user(bot, uid: int) -> str:
    ok = repo.unban(uid)
    await _try(bot.unban_chat_member(config.MARKET_CHAT_ID, uid, only_if_banned=True))
    return f"User {uid} unbanned. They must request access again." if ok else "That user was not banned."


async def recover(bot, link: str) -> tuple[int, int]:
    """Send the replacement group link to every member who consented. Returns (sent, failed)."""
    sent = failed = 0
    for uid in repo.recover_targets():
        if await _try(bot.send_message(
            uid, f"The group has moved. Join the new group here (an admin approves requests):\n{link}"
        )) is None:
            failed += 1
        else:
            sent += 1
        await asyncio.sleep(0.05)   # stay under Telegram's broadcast limits
    return sent, failed


def format_order_line(o) -> str:
    return (
        f"#{o['id']} [{o['status']}] customer {o['customer_id']} driver {o['driver_id'] or '-'} "
        f"{utils.money(o['total_cents'])} created {o['created_at']}"
    )


# ===================================================================== cleanup

async def run_cleanup(bot) -> dict:
    """Cancel abandoned drafts, fail stuck orders, and delete location, address and spot photo
    after the retention window (including the driver-chat messages that hold them)."""
    now = utils.now_utc()
    stats = {"drafts": 0, "stale": 0, "scrubbed": 0}

    for o in repo.stale_drafts(utils.to_s(now - timedelta(hours=DRAFT_MAX_AGE_HOURS))):
        if repo.transition(o["id"], states.CANCELLED, "system", "draft_timeout", expected_from=states.DRAFT):
            stats["drafts"] += 1

    for o in repo.stale_orders(utils.to_s(now - timedelta(hours=config.STALE_ORDER_HOURS))):
        row = repo.transition(o["id"], states.FAILED, "system", "stale")
        if row:
            stats["stale"] += 1
            await _try(bot.send_message(o["customer_id"], f"Order #{o['id']} was closed because it was inactive."))
            if o["driver_id"]:
                await _try(bot.send_message(o["driver_id"], f"Order #{o['id']} was closed because it was inactive."))
            await notify_admins(bot, f"Order #{o['id']} was closed as stale.")

    for o in repo.orders_to_scrub(utils.to_s(now - timedelta(hours=config.CLEANUP_AFTER_HOURS))):
        if o["driver_id"]:
            for key in ("spot_msg_id", "loc_msg_id", "note_msg_id"):
                if o[key]:
                    await _try(bot.delete_message(o["driver_id"], o[key]))
        repo.scrub_order(o["id"])
        stats["scrubbed"] += 1
    return stats
