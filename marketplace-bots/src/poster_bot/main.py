"""Poster bot: posts queued nightlife media to the PUBLIC channel.  python -m src.poster_bot.main

Public-surface rule: only nightlife content goes through here. Never products, prices,
or alcohol, vape or adult-item promotion. The queue is filled by scraper.py or /add."""

import logging

from telegram.ext import Application, CommandHandler

from src import config
from src.db import repo

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("poster_bot")


def admin_only(handler):
    async def wrapper(update, context):
        if update.effective_user.id not in config.ADMIN_IDS:
            return None
        return await handler(update, context)

    return wrapper


async def post_next(bot) -> str:
    item = repo.next_media()
    if item is None:
        return "queue empty"
    if config.DRY_RUN:
        log.info("[dry-run] would post item %s: %s", item["id"], item["caption"])
        repo.mark_media(item["id"], "posted")
        return f"dry-run item {item['id']}"
    try:
        if item["media_type"] == "photo" and item["media_url"]:
            await bot.send_photo(config.CHANNEL_ID, item["media_url"], caption=item["caption"])
        elif item["media_type"] == "video" and item["media_url"]:
            await bot.send_video(config.CHANNEL_ID, item["media_url"], caption=item["caption"])
        else:
            await bot.send_message(config.CHANNEL_ID, item["caption"])
    except Exception:
        log.exception("Failed posting item %s", item["id"])
        repo.mark_media(item["id"], "failed")
        return f"failed item {item['id']}"
    repo.mark_media(item["id"], "posted")
    return f"posted item {item['id']}"


async def drop_job(context) -> None:
    log.info("Channel drop: %s", await post_next(context.bot))


@admin_only
async def add_cmd(update, context) -> None:
    """/add <media_url> | <caption>"""
    text = update.message.text.partition(" ")[2]
    media_url, _, caption = (p.strip() for p in text.partition("|"))
    if not media_url:
        await update.message.reply_text("Usage: /add <media_url> | <caption>")
        return
    ok = repo.add_media(source_url=media_url, media_url=media_url, caption=caption)
    await update.message.reply_text("Queued." if ok else "Already in the queue.")


@admin_only
async def queue_cmd(update, context) -> None:
    await update.message.reply_text(f"{repo.queue_size()} items queued.")


@admin_only
async def dropnow_cmd(update, context) -> None:
    await update.message.reply_text(await post_next(context.bot))


def build_app() -> Application:
    config.require("POSTER_BOT_TOKEN", "CHANNEL_ID", "ADMIN_IDS")
    repo.init()
    app = Application.builder().token(config.POSTER_BOT_TOKEN).build()
    app.add_handler(CommandHandler("add", add_cmd))
    app.add_handler(CommandHandler("queue", queue_cmd))
    app.add_handler(CommandHandler("dropnow", dropnow_cmd))
    app.job_queue.run_repeating(drop_job, interval=config.POSTER_INTERVAL_MIN * 60, first=30, name="channel_drop")
    return app


def main() -> None:
    build_app().run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
