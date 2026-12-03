"""Menu Drop bot logic: pick the next menu, post it, close the previous post.
Handlers and jobs call these functions; tests call them with a fake bot."""

from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src import config
from src.common import utils
from src.common.notify import notify_admins
from src.db import repo

log = logging.getLogger("menu_bot")

CAPTION_LIMIT = 1024
ORDER_BOT_NAME = "order_bot"


def build_post_body(menu, items) -> str:
    lines = [menu["title"], f"Area: {menu['area']}", ""]
    lines += [f"- {i['name']}: {utils.money(i['price_cents'])}" for i in items]
    lines += ["", "Tap Order below. Cash on delivery.", "Adults only (18+). Photo ID is checked at handover."]
    return "\n".join(lines)


def order_url(post_id: int) -> str:
    return f"https://t.me/{config.ORDER_BOT_USERNAME}?start=order_{post_id}"


def skip_reason(menu, local_now) -> str | None:
    """Why a menu is not eligible right now, or None if it is."""
    if menu["status"] != "active":
        return "paused"
    if not utils.in_window(local_now, menu["window_start"], menu["window_end"]):
        return "outside its active window"
    if not repo.menu_items(menu["id"]):
        return "no items"
    if not (repo.driver_available(menu["driver_id"]) or repo.driver_available(menu["backup_driver_id"])):
        return "driver offline"
    return None


def pick_next(eligible, last_id: int):
    """Round robin: the first eligible menu with an id above the last posted one, else wrap to the first."""
    ordered = sorted(eligible, key=lambda m: m["id"])
    for m in ordered:
        if m["id"] > last_id:
            return m
    return ordered[0]


async def _alert_once(bot, key: str, text: str) -> None:
    """Alert the admins once per problem; the flag is cleared when the problem is gone."""
    if repo.kv_get(key) is None:
        repo.kv_set(key, "1")
        await notify_admins(bot, text)


def _clear_alert(key: str) -> bool:
    if repo.kv_get(key) is not None:
        repo.kv_del(key)
        return True
    return False


async def close_post(bot, post) -> None:
    """Remove the button and mark the post closed. The DB is updated even if Telegram refuses the edit."""
    menu = repo.get_menu(post["menu_id"])
    title = menu["title"] if menu else "Menu"
    text = f"{title}\n\nClosed. Watch for the next drop."
    try:
        if post["has_photo"]:
            await bot.edit_message_caption(
                chat_id=config.MARKET_CHAT_ID, message_id=post["group_message_id"], caption=text, reply_markup=None
            )
        else:
            await bot.edit_message_text(
                chat_id=config.MARKET_CHAT_ID, message_id=post["group_message_id"], text=text, reply_markup=None
            )
    except Exception:
        log.warning("Could not edit group message %s (deleted or too old?)", post["group_message_id"])
    repo.close_post(post["id"])


async def run_drop(bot) -> str:
    """One scheduler tick. Returns a short status string (also shown by /dropnow)."""
    # 1. The Ordering bot must be alive, otherwise nobody could order from a new post.
    age = repo.heartbeat_age(ORDER_BOT_NAME)
    if age is None or age > config.HEARTBEAT_STALE_SEC:
        log.warning("Ordering bot heartbeat missing or stale; drops paused")
        await _alert_once(bot, "alert:order_bot_down", "The Ordering bot looks offline. Menu drops are paused until it is back.")
        return "paused: the Ordering bot is offline"
    if _clear_alert("alert:order_bot_down"):
        await notify_admins(bot, "The Ordering bot is back. Menu drops resume.")

    # 2. Find eligible menus and log why others were skipped.
    local = utils.local_now()
    eligible = []
    for menu in repo.active_menus():
        reason = skip_reason(menu, local)
        if reason:
            log.info("Skipping menu %s (%s): %s", menu["id"], menu["title"], reason)
        else:
            eligible.append(menu)
    if not eligible:
        await _alert_once(bot, "alert:none_eligible", "No menu can be posted right now (paused, outside its window, or driver offline).")
        return "nothing eligible"

    # 3. Round robin.
    last_id = int(repo.kv_get("menu_rr_last", "0") or 0)
    menu = pick_next(eligible, last_id)
    items = repo.menu_items(menu["id"])
    body = build_post_body(menu, items)
    has_photo = bool(menu["photo_file_id"])
    if has_photo and len(body) > CAPTION_LIMIT:
        body = body[: CAPTION_LIMIT - 1] + "\u2026"

    if config.DRY_RUN:
        log.info("[dry-run] would post menu %s:\n%s", menu["id"], body)
        repo.kv_set("menu_rr_last", str(menu["id"]))
        return f"dry-run: menu {menu['id']}"

    # 4. Create the post row first so the button can carry its id.
    post_id = repo.create_post(menu["id"], body, has_photo)
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Order", url=order_url(post_id))]])
    try:
        if has_photo:
            msg = await bot.send_photo(config.MARKET_CHAT_ID, menu["photo_file_id"], caption=body, reply_markup=keyboard)
        else:
            msg = await bot.send_message(config.MARKET_CHAT_ID, body, reply_markup=keyboard)
    except Exception:
        log.exception("Posting menu %s failed", menu["id"])
        repo.delete_post(post_id)
        await _alert_once(bot, "alert:post_failed", "Posting a menu to the group failed. Is the bot still admin in the group?")
        return "failed: could not post"

    repo.set_post_message(post_id, msg.message_id)
    repo.mark_menu_posted(menu["id"])
    repo.kv_set("menu_rr_last", str(menu["id"]))
    _clear_alert("alert:none_eligible")
    _clear_alert("alert:post_failed")

    # 5. Only now close the previous posts, so a failed send never leaves the group with no open menu.
    for old in repo.open_posts(exclude_id=post_id):
        await close_post(bot, old)
    return f"posted menu {menu['id']} as post {post_id}"
