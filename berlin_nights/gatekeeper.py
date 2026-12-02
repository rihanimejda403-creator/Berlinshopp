"""GATEKEEPER BOT: vets members for the private group (rules 3, 4, 10).

    BN_ENV_FILE=.env.test python -m berlin_nights.gatekeeper

Flow: /start -> consent (18+) -> selfie (if REQUIRE_SELFIE) -> admin approve/reject
      -> single-use invite link (member_limit=1, short expiry) -> join.

Selfies (rule 4): never downloaded or stored. The bot copies the photo to the
review chat with protect_content (no forwarding/saving), and deletes every copy,
plus the applicant's original, as soon as an admin decides. Only the Telegram
ID, status and timestamps go into the database.

The bot must be an admin of the marketplace group with "Invite users" and
"Ban users" rights (admins can always post, so menu drops need nothing extra). Admins must press
/start on this bot once. Menu drops: see drops.py.

User commands:  /start  /invite
Admin commands: /pending  /stats  /reset <id>  /ban <id>  /migrate confirm
Menu drops:     /drop <text> (or photo captioned /drop <text>)  /drops  /schedule <id> <HH:MM>  /redrop <id>
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from telegram import (Bot, ChatMember, InlineKeyboardButton, InlineKeyboardMarkup,
                      Message, Update)
from telegram.constants import ChatType, ParseMode
from telegram.error import Forbidden, TelegramError
from telegram.ext import (Application, CallbackQueryHandler, ChatMemberHandler,
                          CommandHandler, ContextTypes, MessageHandler, filters)

from . import drops
from .access import classify_join, cooldown_left, invite_expiry, link_name
from .common import admin_only, int_arg, setup_logging
from .config import ConfigError, Settings, load_settings
from .db import Database, now_iso
from .textutil import escape

log = logging.getLogger("gatekeeper")

IN_GROUP = {ChatMember.MEMBER, ChatMember.ADMINISTRATOR, ChatMember.OWNER, ChatMember.RESTRICTED}


# -------------------------------------------------------------------- texts
def consent_text(s: Settings) -> str:
    lines = [
        "Welcome. Before you request access, please confirm:",
        "",
        "• I am 18 or older.",
        "• I will not share invite links, screenshots or content from the group.",
        "• Age-restricted items are only handed over after an ID check.",
    ]
    if s.require_selfie:
        lines.append("• I will send one selfie for a manual check. It goes to the admins only, "
                     "is never stored, and is deleted right after the decision.")
    if s.privacy_url:
        lines += ["", f"Privacy policy: {s.privacy_url}"]
    return "\n".join(lines)


CONSENT_KB = InlineKeyboardMarkup([[InlineKeyboardButton("I agree, I am 18+", callback_data="consent:yes"),
                                    InlineKeyboardButton("No", callback_data="consent:no")]])
ASK_SELFIE = "Thanks. Please send one selfie as a photo (not a file). Admins check it by hand."
SUBMITTED = "Thanks, your request is with the admins. You'll get a message here once it's decided."
DECLINED = "No problem. Nothing was saved. Send /start if you change your mind."
REJECTED = "Sorry, your request was not approved."
ALREADY_PENDING = "Your request is still being reviewed."
NOT_NEEDED = "No photo is needed right now, so it was deleted."
BANNED = "Access is not available."


def review_kb(telegram_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"review:approve:{telegram_id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"review:reject:{telegram_id}"),
    ]])


# ------------------------------------------------------------------ helpers
def _now() -> datetime:
    return datetime.now(timezone.utc)


async def notify_reviewers(bot: Bot, s: Settings, text: str) -> None:
    for chat in s.review_chats:
        try:
            await bot.send_message(chat, text, parse_mode=ParseMode.HTML)
        except TelegramError as e:
            log.error("could not message review chat %s: %s", chat, e)


async def purge_review_messages(bot: Bot, s: Settings, db: Database, telegram_id: int) -> None:
    """Delete every selfie copy / review card for this applicant (rule 4)."""
    failed = 0
    for chat_id, message_id in db.pop_review_messages(telegram_id):
        try:
            await bot.delete_message(chat_id, message_id)
        except TelegramError as e:
            failed += 1
            log.error("could not delete review message %s/%s: %s", chat_id, message_id, e)
    if failed:
        await notify_reviewers(bot, s, f"⚠️ Could not auto-delete {failed} message(s) for applicant "
                                       f"{telegram_id}. Delete them by hand NOW (rule 4).")


async def send_invite(bot: Bot, s: Settings, db: Database, telegram_id: int) -> bool:
    link = await bot.create_chat_invite_link(
        s.market_chat_id, name=link_name(telegram_id), member_limit=1,
        expire_date=invite_expiry(_now(), s.invite_expire_min))
    try:
        await bot.send_message(
            telegram_id,
            f"You're in. This link works once and expires in {s.invite_expire_min} minutes:\n"
            f"{link.invite_link}\n\nIf it expires, send /invite. Don't share it.",
            protect_content=True)
    except Forbidden:
        await bot.revoke_chat_invite_link(s.market_chat_id, link.invite_link)
        return False
    db.update_app(telegram_id, invite_sent_at=now_iso())
    return True


async def submit_for_review(bot: Bot, s: Settings, db: Database, user, photo_msg: Message | None) -> bool:
    """Send the application (and selfie copy) to the review chats. True if any admin got it."""
    who = f'<a href="tg://user?id={user.id}">{escape(user.full_name)}</a> (id <code>{user.id}</code>)'
    delivered = 0
    for chat in s.review_chats:
        try:
            if photo_msg is not None:
                sent = await bot.copy_message(chat, from_chat_id=photo_msg.chat_id,
                                              message_id=photo_msg.message_id,
                                              caption=f"Application from {who}",
                                              parse_mode=ParseMode.HTML,
                                              reply_markup=review_kb(user.id), protect_content=True)
            else:
                sent = await bot.send_message(chat, f"Application from {who} (no selfie step)",
                                              parse_mode=ParseMode.HTML, reply_markup=review_kb(user.id))
            db.add_review_message(user.id, chat, sent.message_id)
            delivered += 1
        except TelegramError as e:
            log.error("review chat %s unreachable: %s (admin must /start the bot)", chat, e)
    return delivered > 0


# ------------------------------------------------------------- user flow
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    s, db = context.bot_data["settings"], context.bot_data["db"]
    uid = update.effective_user.id
    app = db.get_app(uid)
    status = app["status"] if app else None

    if uid in s.admin_ids and not context.args:
        await update.message.reply_text("Admin: you will now receive applications here.\n"
                                        + __doc__.split("User commands:", 1)[1].strip())
        return
    if status == "banned":
        await update.message.reply_text(BANNED)
    elif status == "approved":
        await update.message.reply_text("You're already approved. Send /invite for a fresh link.")
    elif status == "pending":
        await update.message.reply_text(ALREADY_PENDING)
    elif status == "rejected":
        await update.message.reply_text(REJECTED)
    elif status == "awaiting_selfie":
        await update.message.reply_text(ASK_SELFIE)
    else:
        await update.message.reply_text(consent_text(context.bot_data["settings"]), reply_markup=CONSENT_KB,
                                        disable_web_page_preview=True)


async def on_consent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    s, db = context.bot_data["settings"], context.bot_data["db"]
    uid = q.from_user.id
    await q.answer()
    await q.edit_message_reply_markup(None)
    if q.data == "consent:no":
        await q.message.reply_text(DECLINED)
        return

    next_status = "awaiting_selfie" if s.require_selfie else "pending"
    fields = {"consented_at": now_iso()}
    if not s.require_selfie:
        fields["submitted_at"] = now_iso()
    if not db.transition(uid, next_status, from_=(None, "consented"), **fields):
        await q.message.reply_text("You already have a request. Send /start to see its status.")
        return

    if s.require_selfie:
        await q.message.reply_text(ASK_SELFIE)
        return
    if await submit_for_review(context.bot, s, db, q.from_user, None):
        await q.message.reply_text(SUBMITTED)
    else:
        db.delete_app(uid)
        await q.message.reply_text("Reviews are paused right now. Please try again later.")


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s, db = context.bot_data["settings"], context.bot_data["db"]
    msg, user = update.message, update.effective_user
    if user.id in s.admin_ids and drops.is_drop_caption(getattr(msg, "caption", None)):
        await drops.on_drop_photo(update, context)   # product photo, never a selfie
        return
    app = db.get_app(user.id)
    if not app or app["status"] != "awaiting_selfie":
        await _safe_delete(msg)
        hint = (" To make a menu drop, send the photo with the caption /drop <text>."
                if user.id in s.admin_ids else "")
        await context.bot.send_message(user.id, NOT_NEEDED + hint)
        return
    if not db.transition(user.id, "pending", from_=("awaiting_selfie",), submitted_at=now_iso()):
        return
    # the applicant's own copy is deleted after the decision too
    db.add_review_message(user.id, msg.chat_id, msg.message_id)
    if await submit_for_review(context.bot, s, db, user, msg):
        await msg.reply_text(SUBMITTED)
    else:
        await purge_review_messages(context.bot, s, db, user.id)
        db.transition(user.id, "awaiting_selfie", from_=("pending",))
        await context.bot.send_message(user.id, "Reviews are paused right now. Your photo was deleted; "
                                                "please send it again later.")


async def on_other_private(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Anything that isn't a command or photo in a private chat."""
    db = context.bot_data["db"]
    app = db.get_app(update.effective_user.id)
    if app and app["status"] == "awaiting_selfie":
        if update.message.document or update.message.video or update.message.video_note:
            await _safe_delete(update.message)
        await update.message.reply_text(ASK_SELFIE)
    else:
        await update.message.reply_text("Send /start to begin.")


async def cmd_invite(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    s, db = context.bot_data["settings"], context.bot_data["db"]
    uid = update.effective_user.id
    app = db.get_app(uid)
    if not app or app["status"] != "approved":
        await update.message.reply_text("You don't have an approved request. Send /start.")
        return
    try:
        member = await context.bot.get_chat_member(s.market_chat_id, uid)
        if member.status in IN_GROUP:
            await update.message.reply_text("You're already in the group.")
            return
    except TelegramError:
        pass
    wait = cooldown_left(app["invite_sent_at"], _now(), s.invite_cooldown_min)
    if wait:
        await update.message.reply_text(f"Please wait {wait} min before asking for a new link.")
        return
    try:
        await send_invite(context.bot, s, db, uid)
    except TelegramError as e:
        log.error("invite link for %s failed: %s", uid, e)
        await update.message.reply_text("Couldn't create a link right now. The admins have been told; try again later.")
        await notify_reviewers(context.bot, s, f"⚠️ /invite for <code>{uid}</code> failed: {escape(str(e))}. "
                                               "Is the bot still an admin with 'Invite users' in the group?")


# ------------------------------------------------------------ admin review
async def on_review(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    s, db = context.bot_data["settings"], context.bot_data["db"]
    if q.from_user.id not in s.admin_ids:
        await q.answer("Not allowed.", show_alert=True)
        return
    _, action, tid = q.data.split(":")
    tid = int(tid)
    to = "approved" if action == "approve" else "rejected"
    if not db.transition(tid, to, from_=("pending",), decided_at=now_iso(), decided_by=q.from_user.id):
        await q.answer("Already decided.", show_alert=True)
        return
    await q.answer("Done.")
    await purge_review_messages(context.bot, s, db, tid)

    note = ""
    try:
        if to == "approved":
            if not await send_invite(context.bot, s, db, tid):
                note = " (user has blocked the bot; they can /start and /invite later)"
        else:
            await context.bot.send_message(tid, REJECTED)
    except TelegramError as e:
        note = f" (could not message user: {escape(str(e))})"
    await notify_reviewers(context.bot, s, f"Applicant <code>{tid}</code> {to} by "
                                           f"{escape(q.from_user.full_name)}{note}")


@admin_only
async def cmd_pending(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    ids = context.bot_data["db"].app_ids("pending")
    await update.message.reply_text(
        "Pending: " + (", ".join(map(str, ids)) if ids else "none")
        + "\n(Their review cards are in the review chat.)")


@admin_only
async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    counts = context.bot_data["db"].app_counts()
    await update.message.reply_text("\n".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "No applications.")


@admin_only
async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Forget an application so the user can apply again (used in testing too)."""
    s, db = context.bot_data["settings"], context.bot_data["db"]
    tid = int_arg(context)
    if tid is None:
        await update.message.reply_text("Usage: /reset <telegram id>")
        return
    await purge_review_messages(context.bot, s, db, tid)
    ok = db.delete_app(tid)
    await update.message.reply_text(f"{tid} reset." if ok else f"No application for {tid}.")


@admin_only
async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s, db = context.bot_data["settings"], context.bot_data["db"]
    tid = int_arg(context)
    if tid is None:
        await update.message.reply_text("Usage: /ban <telegram id>")
        return
    await purge_review_messages(context.bot, s, db, tid)
    db.transition(tid, "banned", decided_at=now_iso(), decided_by=update.effective_user.id)
    try:
        await context.bot.ban_chat_member(s.market_chat_id, tid)
        await update.message.reply_text(f"{tid} banned and removed from the group.")
    except TelegramError as e:
        await update.message.reply_text(f"{tid} marked banned; removing from group failed: {e}")


@admin_only
async def cmd_migrate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Recovery: send every approved member a link to the CURRENT MARKET_CHAT_ID.

    Use after switching MARKET_CHAT_ID to the backup group (deploy/recovery.md).
    """
    s, db = context.bot_data["settings"], context.bot_data["db"]
    ids = db.app_ids("approved")
    if context.args != ["confirm"]:
        await update.message.reply_text(
            f"This sends a new single-use link for group {s.market_chat_id} to {len(ids)} approved "
            "members. Check MARKET_CHAT_ID first. Then send: /migrate confirm")
        return
    sent = blocked = failed = 0
    for tid in ids:
        db.update_app(tid, joined_at=None)
        try:
            if await send_invite(context.bot, s, db, tid):
                sent += 1
            else:
                blocked += 1
        except TelegramError as e:
            failed += 1
            log.error("migrate invite to %s failed: %s", tid, e)
        await asyncio.sleep(0.1)  # stay well under Telegram's ~30 msg/s limit
    await update.message.reply_text(f"Migration links sent: {sent}, blocked bot: {blocked}, failed: {failed}.")


# --------------------------------------------------------- group joins
async def on_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s, db = context.bot_data["settings"], context.bot_data["db"]
    cmu = update.chat_member
    if cmu.chat.id != s.market_chat_id:
        return
    was_in = cmu.old_chat_member.status in IN_GROUP
    is_in = cmu.new_chat_member.status in IN_GROUP
    if was_in or not is_in:
        return
    user = cmu.new_chat_member.user
    if user.id in s.admin_ids or user.is_bot:
        return

    app = db.get_app(user.id)
    approved = bool(app and app["status"] == "approved")
    link = cmu.invite_link
    verdict = classify_join(user_id=user.id, approved=approved,
                            link_name_=link.name if link else None)
    if verdict == "ok":
        db.update_app(user.id, joined_at=now_iso())
        return

    who = f"{escape(user.full_name)} (id <code>{user.id}</code>)"
    if verdict == "kick":
        try:
            await context.bot.ban_chat_member(s.market_chat_id, user.id)
            await context.bot.unban_chat_member(s.market_chat_id, user.id, only_if_banned=True)
        except TelegramError as e:
            log.error("kick of %s failed: %s", user.id, e)
        owner = link.name if link else "?"
        await notify_reviewers(context.bot, s, f"🚨 {who} joined with link <code>{escape(owner)}</code> "
                                               "that isn't theirs and was removed. Possible leak (rule 10). "
                                               "Use /ban on the link owner if confirmed.")
    else:
        await notify_reviewers(context.bot, s, f"ℹ️ {who} joined without bot approval "
                                               "(admin link or added by hand). Check and /ban if needed.")


async def _safe_delete(msg: Message) -> None:
    try:
        await msg.delete()
    except TelegramError as e:
        log.error("could not delete message %s: %s", msg.message_id, e)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("handler error", exc_info=context.error)


# --------------------------------------------------------------------- main
def build_app(settings: Settings, db: Database) -> Application:
    app = Application.builder().token(settings.gatekeeper_token).build()
    app.bot_data.update(settings=settings, db=db)
    private = filters.ChatType.PRIVATE
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("invite", cmd_invite))
    for name, fn in [("pending", cmd_pending), ("stats", cmd_stats), ("reset", cmd_reset),
                     ("ban", cmd_ban), ("migrate", cmd_migrate),
                     ("drop", drops.cmd_drop), ("drops", drops.cmd_drops),
                     ("schedule", drops.cmd_schedule), ("redrop", drops.cmd_redrop)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_consent, pattern=r"^consent:(yes|no)$"))
    app.add_handler(CallbackQueryHandler(on_review, pattern=r"^review:(approve|reject):\d+$"))
    app.add_handler(CallbackQueryHandler(drops.on_drop_button, pattern=r"^drop:(post|discard):\d+$"))
    app.job_queue.run_repeating(drops.drop_job, interval=60, first=10, name="drops")
    app.add_handler(MessageHandler(private & filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(private & ~filters.COMMAND, on_other_private))
    app.add_handler(ChatMemberHandler(on_member_update, ChatMemberHandler.CHAT_MEMBER))
    app.add_error_handler(on_error)
    return app


def main() -> None:
    setup_logging()
    settings = load_settings()
    try:
        settings.require("gatekeeper_token", "market_chat_id", "admin_ids")
    except ConfigError as e:
        raise SystemExit(str(e))
    db = Database(settings.db_path)
    stuck = db.recover_interrupted_drops()
    if stuck:
        log.warning("%d drop(s) were interrupted mid-send; marked failed (see /drops)", stuck)
    log.info("gatekeeper starting (selfie step %s)", "on" if settings.require_selfie else "off")
    build_app(settings, db).run_polling(allowed_updates=["message", "callback_query", "chat_member"])


if __name__ == "__main__":
    main()
