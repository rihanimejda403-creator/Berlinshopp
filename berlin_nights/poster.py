"""POSTER BOT: posts approved queue items to the public channel.

    BN_ENV_FILE=.env.test python -m berlin_nights.poster

DRY_RUN=true (the default) sends each post to the admins instead of the
channel, so posts can be reviewed by hand (section 7).

Admin commands (private chat with the bot):
  /status            queue counts and settings
  /queue             items waiting for review (pending + flagged)
  /show <id>         preview one item exactly as it would be posted
  /approve <id>      allow an item to be posted
  /skip <id>         never post an item
  /add <url> <text>  add an item by hand
  /dropnow           post the next approved item now
"""
from __future__ import annotations

import logging
from datetime import timedelta

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

from . import content_filter
from .captions import build_caption, make_summary
from .common import admin_only, int_arg, setup_logging
from .config import ConfigError, Settings, load_settings
from .db import Database
from .textutil import escape, normalize_url

log = logging.getLogger("poster")


# ------------------------------------------------------------------ posting
async def alert(bot: Bot, settings: Settings, text: str) -> None:
    for chat in settings.review_chats:
        try:
            await bot.send_message(chat, f"⚠️ {text}"[:4000])
        except TelegramError as e:
            log.error("alert to %s failed: %s (has the admin pressed /start?)", chat, e)


def teaser_markup(settings: Settings) -> InlineKeyboardMarkup | None:
    if not settings.gatekeeper_username:
        return None
    url = f"https://t.me/{settings.gatekeeper_username}?start=channel"
    return InlineKeyboardMarkup([[InlineKeyboardButton("Request access", url=url)]])


def teaser_allowed(settings: Settings) -> bool:
    return bool(settings.teaser_every and settings.gatekeeper_username
                and content_filter.is_clean(settings.teaser_text))


async def publish(bot: Bot, settings: Settings, text: str, markup=None) -> int | None:
    """Send to the channel, or to the admins in dry-run. Returns channel message id."""
    if settings.dry_run:
        log.info("[dry-run] post:\n%s", text)
        for chat in settings.review_chats:
            await bot.send_message(chat, "🧪 DRY RUN, would post:\n\n" + text,
                                   parse_mode=ParseMode.HTML, reply_markup=markup)
        return None
    msg = await bot.send_message(settings.channel_id, text, parse_mode=ParseMode.HTML,
                                 reply_markup=markup)
    return msg.message_id


async def post_next(bot: Bot, settings: Settings, db: Database) -> str:
    """Post one thing. Returns 'teaser', 'posted', 'empty' or 'failed'."""
    since_teaser = int(db.kv_get("posts_since_teaser", "0"))
    if teaser_allowed(settings) and since_teaser >= settings.teaser_every:
        try:
            await publish(bot, settings, escape(settings.teaser_text), teaser_markup(settings))
            db.kv_set("posts_since_teaser", "0")
            return "teaser"
        except TelegramError as e:
            await alert(bot, settings, f"Teaser post failed: {e}")
            return "failed"

    item = db.next_approved()
    if item is None:
        if db.kv_get("empty_alerted") != "1":
            await alert(bot, settings, "Post queue is empty. Approve items with /queue or add with /add.")
            db.kv_set("empty_alerted", "1")
        return "empty"
    db.kv_set("empty_alerted", "0")

    try:
        message_id = await publish(bot, settings, item["caption"])
    except TelegramError as e:
        db.mark_failed(item["id"], str(e))
        await alert(bot, settings, f"Post #{item['id']} failed: {e}")
        return "failed"
    db.mark_posted(item["id"], message_id, note="dry_run" if settings.dry_run else None)
    db.kv_set("posts_since_teaser", str(since_teaser + 1))
    return "posted"


async def post_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    s, db = context.bot_data["settings"], context.bot_data["db"]
    result = await post_next(context.bot, s, db)
    log.info("scheduled post: %s", result)


# ----------------------------------------------------------------- commands
@admin_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(__doc__.split("Admin commands", 1)[1].strip(": \n"))


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s, db = context.bot_data["settings"], context.bot_data["db"]
    counts = db.queue_counts()
    lines = [
        "Mode: " + ("DRY RUN (posts go to admins)" if s.dry_run else "LIVE"),
        f"Interval: every {s.post_interval_min} min (~{24 * 60 // max(s.post_interval_min, 1)}/day)",
        f"Auto-approve: {s.auto_approve}",
        f"Teaser: every {s.teaser_every} posts" if teaser_allowed(s) else "Teaser: off",
        "Queue: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "empty"),
    ]
    if s.teaser_every and not content_filter.is_clean(s.teaser_text):
        lines.append("⚠️ TEASER_TEXT fails the content filter, teaser disabled: "
                     + "; ".join(content_filter.check(s.teaser_text)))
    await update.message.reply_text("\n".join(lines))


@admin_only
async def cmd_queue(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.bot_data["db"]
    rows = db.list_items(("flagged", "pending"), limit=25)
    if not rows:
        await update.message.reply_text("Nothing waiting for review.")
        return
    lines = []
    for r in rows:
        head = r["title"] or (r["summary"] or "")[:60]
        flag = f"\n   ⚑ {r['flag_reason']}" if r["flag_reason"] else ""
        lines.append(f"#{r['id']} [{r['status']}] {r['source']}: {head}{flag}")
    await update.message.reply_text("\n".join(lines) + "\n\n/show <id>, /approve <id>, /skip <id>",
                                    disable_web_page_preview=True)


@admin_only
async def cmd_show(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    item_id = int_arg(context)
    item = context.bot_data["db"].get_item(item_id) if item_id else None
    if item is None:
        await update.message.reply_text("Usage: /show <id>")
        return
    flag = f"\n⚑ {escape(item['flag_reason'])}" if item["flag_reason"] else ""
    await update.message.reply_text(f"#{item['id']} [{item['status']}]{flag}\n\n{item['caption']}",
                                    parse_mode=ParseMode.HTML)


@admin_only
async def cmd_approve(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    item_id = int_arg(context)
    ok = item_id and context.bot_data["db"].set_item_status(
        item_id, "approved", from_=("pending", "flagged", "failed", "skipped"))
    await update.message.reply_text(f"#{item_id} approved." if ok else "Usage: /approve <id> (pending/flagged item)")


@admin_only
async def cmd_skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    item_id = int_arg(context)
    ok = item_id and context.bot_data["db"].set_item_status(
        item_id, "skipped", from_=("pending", "flagged", "approved", "failed"))
    await update.message.reply_text(f"#{item_id} skipped." if ok else "Usage: /skip <id>")


@admin_only
async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s, db = context.bot_data["settings"], context.bot_data["db"]
    if len(context.args) < 2 or not context.args[0].startswith("http"):
        await update.message.reply_text("Usage: /add <source url> <your short text>")
        return
    url = normalize_url(context.args[0])
    text = update.message.text.split(maxsplit=2)[2]
    summary = make_summary(text, title=None, max_chars=s.summary_max_chars)
    source_name = url.split("/")[2].removeprefix("www.")
    caption = build_caption(summary=summary, source_name=source_name, source_url=url,
                            signature=s.channel_signature)
    reasons = content_filter.check(summary)
    new_id = db.add_item(source=f"manual:{source_name}", source_url=url, summary=summary,
                         caption=caption, status="flagged" if reasons else "approved",
                         flag_reason="; ".join(reasons) or None)
    if new_id is None:
        await update.message.reply_text("That URL is already in the queue.")
    elif reasons:
        await update.message.reply_text(f"#{new_id} added but FLAGGED ({'; '.join(reasons)}). "
                                        "Public posts must stay clean (rule 1). /show to check, "
                                        "/approve only if it really is fine.")
    else:
        await update.message.reply_text(f"#{new_id} added and approved.")


@admin_only
async def cmd_dropnow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    result = await post_next(context.bot, context.bot_data["settings"], context.bot_data["db"])
    await update.message.reply_text(f"Result: {result}")


# --------------------------------------------------------------------- main
def build_app(settings: Settings, db: Database) -> Application:
    app = Application.builder().token(settings.poster_token).build()
    app.bot_data.update(settings=settings, db=db)
    for name, fn in [("start", cmd_start), ("help", cmd_start), ("status", cmd_status),
                     ("queue", cmd_queue), ("show", cmd_show), ("approve", cmd_approve),
                     ("skip", cmd_skip), ("add", cmd_add), ("dropnow", cmd_dropnow)]:
        app.add_handler(CommandHandler(name, fn))
    app.job_queue.run_repeating(post_job, interval=timedelta(minutes=settings.post_interval_min),
                                first=timedelta(minutes=1), name="post")
    return app


def main() -> None:
    setup_logging()
    settings = load_settings()
    try:
        settings.require("poster_token", "admin_ids")
        if not settings.dry_run:
            settings.require("channel_id")
    except ConfigError as e:
        raise SystemExit(str(e))
    if settings.teaser_every and not content_filter.is_clean(settings.teaser_text):
        log.error("TEASER_TEXT fails the content filter; teaser disabled: %s",
                  content_filter.check(settings.teaser_text))
    db = Database(settings.db_path)
    log.info("poster starting (%s)", "DRY RUN" if settings.dry_run else "LIVE")
    build_app(settings, db).run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
