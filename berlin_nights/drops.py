"""MENU DROPS for the private marketplace group, run by the GATEKEEPER bot.

The poster bot never touches the group (bot separation, section 3).

Admin flow (private chat with the gatekeeper bot):
  /drop <text>                  text-only drop -> saved as a draft, preview shown
  photo with caption /drop <text>  drop with a product photo -> draft + preview
  preview buttons               ✅ Post now  |  🗑 Discard
  /schedule <id> <HH:MM>        post at that Berlin time (today, or tomorrow if passed)
  /schedule <id> <YYYY-MM-DD HH:MM>
  /drops                        last drops and their status
  /redrop <id>                  copy an old drop into a new draft (reuse a menu)

Every draft is checked with content_filter.check_group (rule 10: no explicit
material, no drug wording). Products, prices and age-restricted items are fine
in the group, never in the public channel. Posts use protect_content so members
can't forward or save them.

Only product photos sent WITH a /drop caption are treated as drops. Every other
photo still goes through the selfie flow, which never stores anything (rule 4).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from . import content_filter
from .common import admin_only, int_arg
from .config import Settings
from .db import Database

log = logging.getLogger("drops")

BERLIN = ZoneInfo("Europe/Berlin")
MAX_CAPTION = 1024   # Telegram limit for photo captions
MAX_TEXT = 4000      # Telegram limit is 4096
CMD = "/drop"

USAGE = ("Make a menu drop for the private group:\n"
         "• text only: /drop <text>\n"
         "• with a photo: send the photo with the caption /drop <text>\n"
         "You'll get a preview with Post now / Discard. To post later: /schedule <id> <HH:MM>")


def drop_kb(drop_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Post now", callback_data=f"drop:post:{drop_id}"),
        InlineKeyboardButton("🗑 Discard", callback_data=f"drop:discard:{drop_id}"),
    ]])


def strip_command(text: str | None) -> str:
    """'/drop hello' or '/drop@my_bot hello' -> 'hello'."""
    parts = (text or "").split(maxsplit=1)
    if not parts or not parts[0].split("@")[0] == CMD:
        return ""
    return parts[1].strip() if len(parts) > 1 else ""


def is_drop_caption(caption: str | None) -> bool:
    first = (caption or "").split(maxsplit=1)
    return bool(first) and first[0].split("@")[0] == CMD


def parse_when(arg: str, now_utc: datetime) -> datetime | None:
    """'21:30' or '2026-12-24 21:30' in Berlin time -> aware UTC datetime. None if invalid."""
    arg = arg.strip()
    local_now = now_utc.astimezone(BERLIN)
    try:
        if len(arg) <= 5:
            t = datetime.strptime(arg, "%H:%M").time()
            when = datetime.combine(local_now.date(), t, tzinfo=BERLIN)
            if when <= local_now:
                when += timedelta(days=1)
        else:
            when = datetime.strptime(arg, "%Y-%m-%d %H:%M").replace(tzinfo=BERLIN)
    except ValueError:
        return None
    if when <= local_now:
        return None
    return when.astimezone(timezone.utc)


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def berlin_str(iso: str | None) -> str:
    if not iso:
        return "-"
    return datetime.fromisoformat(iso).astimezone(BERLIN).strftime("%Y-%m-%d %H:%M")


async def _notify(bot: Bot, s: Settings, text: str) -> None:
    for chat in s.review_chats:
        try:
            await bot.send_message(chat, text)
        except TelegramError as e:
            log.error("could not message review chat %s: %s", chat, e)


# ---------------------------------------------------------------- drafting
async def _send_content(bot: Bot, chat_id, row, **kw):
    if row["photo_file_id"]:
        return await bot.send_photo(chat_id, row["photo_file_id"], caption=row["text"], **kw)
    return await bot.send_message(chat_id, row["text"], **kw)


async def create_draft(bot: Bot, db: Database, chat_id: int, admin_id: int,
                       text: str, photo_file_id: str | None) -> int | None:
    """Validate, save as draft and send the preview. Returns the drop id, or None."""
    limit = MAX_CAPTION if photo_file_id else MAX_TEXT
    if not text:
        await bot.send_message(chat_id, USAGE)
        return None
    if len(text) > limit:
        await bot.send_message(chat_id, f"Too long ({len(text)} characters, max {limit}). Shorten it.")
        return None
    reasons = content_filter.check_group(text)
    if reasons:
        await bot.send_message(chat_id, "Not saved. The group must stay free of explicit material "
                                        f"and drug wording (rule 10): {'; '.join(reasons)}. Rewrite it.")
        return None
    drop_id = db.add_drop(text=text, created_by=admin_id, photo_file_id=photo_file_id)
    row = db.get_drop(drop_id)
    await bot.send_message(chat_id, f"Drop #{drop_id} preview. This is exactly what the group will see:")
    await _send_content(bot, chat_id, row, reply_markup=drop_kb(drop_id))
    await bot.send_message(chat_id, f"Post later instead: /schedule {drop_id} <HH:MM> (Berlin time)")
    return drop_id


@admin_only
async def cmd_drop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.bot_data["db"]
    await create_draft(context.bot, db, update.effective_chat.id, update.effective_user.id,
                       strip_command(update.message.text), None)


async def on_drop_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Called by gatekeeper.on_photo for an ADMIN photo captioned /drop."""
    msg = update.message
    await create_draft(context.bot, context.bot_data["db"], msg.chat_id, update.effective_user.id,
                       strip_command(msg.caption), msg.photo[-1].file_id)


@admin_only
async def cmd_redrop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.bot_data["db"]
    drop_id = int_arg(context)
    old = db.get_drop(drop_id) if drop_id else None
    if old is None:
        await update.message.reply_text("Usage: /redrop <id>  (see /drops)")
        return
    await create_draft(context.bot, db, update.effective_chat.id, update.effective_user.id,
                       old["text"], old["photo_file_id"])


@admin_only
async def cmd_drops(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = context.bot_data["db"].list_drops()
    if not rows:
        await update.message.reply_text("No drops yet. " + USAGE)
        return
    lines = []
    for r in rows:
        when = (f" at {berlin_str(r['scheduled_at'])}" if r["status"] == "scheduled"
                else f" {berlin_str(r['posted_at'])}" if r["status"] == "posted" else "")
        pic = "🖼 " if r["photo_file_id"] else ""
        err = f" ({r['error']})" if r["status"] == "failed" and r["error"] else ""
        lines.append(f"#{r['id']} [{r['status']}{when}] {pic}{r['text'][:50]}{err}")
    await update.message.reply_text("\n".join(lines) + "\n\n/redrop <id> to reuse one.")


@admin_only
async def cmd_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.bot_data["db"]
    drop_id = int_arg(context)
    when = parse_when(" ".join(context.args[1:]), datetime.now(timezone.utc)) if drop_id else None
    if when is None:
        await update.message.reply_text("Usage: /schedule <id> <HH:MM> or /schedule <id> <YYYY-MM-DD HH:MM> "
                                        "(Berlin time, in the future)")
        return
    if db.schedule_drop(drop_id, utc_iso(when), update.effective_user.id):
        await update.message.reply_text(f"Drop #{drop_id} will be posted at "
                                        f"{when.astimezone(BERLIN):%Y-%m-%d %H:%M} (Berlin).")
    else:
        await update.message.reply_text(f"Drop #{drop_id} can't be scheduled (unknown, posted or discarded).")


# ----------------------------------------------------------------- posting
async def post_drop(bot: Bot, s: Settings, db: Database, drop_id: int, by: int | None = None) -> str:
    """Post one drop to the group. Returns 'posted', 'busy' (already taken), 'blocked' or 'failed'."""
    if not db.claim_drop(drop_id, by):
        return "busy"
    row = db.get_drop(drop_id)
    reasons = content_filter.check_group(row["text"])
    if reasons:   # filter got stricter since the draft was made
        db.mark_drop_failed(drop_id, "blocked: " + "; ".join(reasons))
        return "blocked"
    try:
        msg = await _send_content(bot, s.market_chat_id, row, protect_content=True)
    except TelegramError as e:
        db.mark_drop_failed(drop_id, str(e))
        return "failed"
    db.mark_drop_posted(drop_id, msg.message_id)
    return "posted"


async def on_drop_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    s, db = context.bot_data["settings"], context.bot_data["db"]
    if q.from_user.id not in s.admin_ids:
        await q.answer("Not allowed.", show_alert=True)
        return
    _, action, drop_id = q.data.split(":")
    drop_id = int(drop_id)
    if action == "discard":
        ok = db.discard_drop(drop_id)
        await q.answer("Discarded." if ok else "Already handled.")
        if ok:
            await q.edit_message_reply_markup(None)
        return

    result = await post_drop(context.bot, s, db, drop_id, by=q.from_user.id)
    if result == "busy":
        await q.answer("Already posted or handled.", show_alert=True)
        return
    await q.answer({"posted": "Posted.", "blocked": "Blocked by the filter.", "failed": "Failed."}[result])
    await q.edit_message_reply_markup(None)
    row = db.get_drop(drop_id)
    note = f": {row['error']}" if result != "posted" and row["error"] else ""
    await _notify(context.bot, s, f"Drop #{drop_id} {result} by {q.from_user.full_name}{note}")


async def drop_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Every minute: post scheduled drops that are due."""
    s, db = context.bot_data["settings"], context.bot_data["db"]
    for drop_id in db.due_drops(utc_iso(datetime.now(timezone.utc))):
        result = await post_drop(context.bot, s, db, drop_id)
        log.info("scheduled drop #%s: %s", drop_id, result)
        if result in ("posted", "failed", "blocked"):
            row = db.get_drop(drop_id)
            note = f": {row['error']}" if result != "posted" and row["error"] else ""
            await _notify(context.bot, s, f"Scheduled drop #{drop_id} {result}{note}")
