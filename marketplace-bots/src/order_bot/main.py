"""Ordering bot entry point:  python -m src.order_bot.main"""

import logging

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatJoinRequestHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from src import config
from src.db import repo
from src.order_bot.handlers import access, admin, driver, order, relay
from src.order_bot.jobs import jobs

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("order_bot")


async def on_error(update, context) -> None:
    # Never log message contents: only the exception.
    log.error("Unhandled error", exc_info=context.error)


def build_app() -> Application:
    config.require("ORDER_BOT_TOKEN", "MARKET_CHAT_ID", "ADMIN_IDS")
    repo.init()
    app = Application.builder().token(config.ORDER_BOT_TOKEN).build()
    private = filters.ChatType.PRIVATE
    add = app.add_handler

    # access
    add(CommandHandler("start", access.start, filters=private))
    add(CallbackQueryHandler(access.consent_cb, pattern=r"^consent_yes$"))
    add(ChatJoinRequestHandler(access.join_request, chat_id=config.MARKET_CHAT_ID))
    add(CallbackQueryHandler(access.join_decision_cb, pattern=r"^jr_(ok|no):\d+$"))

    # customer
    add(CommandHandler("cancel", order.cancel_cmd, filters=private))
    add(CallbackQueryHandler(order.noop_cb, pattern=r"^noop$"))
    add(CallbackQueryHandler(order.qty_cb, pattern=r"^q:\d+:\d+:-?1$"))
    add(CallbackQueryHandler(order.done_cb, pattern=r"^qd:\d+$"))
    add(CallbackQueryHandler(order.confirm_cb, pattern=r"^cf:\d+$"))
    add(CallbackQueryHandler(order.cancel_cb, pattern=r"^(cx|ccy):\d+$"))
    add(CallbackQueryHandler(order.keep_cb, pattern=r"^ccn:\d+$"))

    # driver
    add(CommandHandler("online", driver.online_cmd, filters=private))
    add(CommandHandler("offline", driver.offline_cmd, filters=private))
    add(CommandHandler("myorders", driver.myorders_cmd, filters=private))
    add(CallbackQueryHandler(driver.accept_cb, pattern=r"^ac:\d+$"))
    add(CallbackQueryHandler(driver.decline_cb, pattern=r"^dc:\d+$"))
    add(CallbackQueryHandler(driver.status_cb, pattern=r"^st:\d+:(ow|ar|dl)$"))
    add(CallbackQueryHandler(driver.idok_cb, pattern=r"^idok:\d+$"))
    add(CallbackQueryHandler(driver.idno_cb, pattern=r"^idno:\d+$"))
    add(CallbackQueryHandler(driver.cancel_menu_cb, pattern=r"^cn:\d+$"))
    add(CallbackQueryHandler(driver.cancel_reason_cb, pattern=r"^cr:\d+:[a-z]{2}$"))
    add(CallbackQueryHandler(driver.back_cb, pattern=r"^cb:\d+$"))
    add(CallbackQueryHandler(driver.focus_cb, pattern=r"^fc:\d+$"))

    # admin
    add(CommandHandler("orders", admin.orders_cmd, filters=private))
    add(CommandHandler("order", admin.order_cmd, filters=private))
    add(CommandHandler("cancelorder", admin.cancelorder_cmd, filters=private))
    add(CommandHandler("ban", admin.ban_cmd, filters=private))
    add(CommandHandler("unban", admin.unban_cmd, filters=private))
    add(CommandHandler("members", admin.members_cmd, filters=private))
    add(CommandHandler("recover", admin.recover_cmd, filters=private))
    add(CallbackQueryHandler(admin.recover_cb, pattern=r"^rec_(yes|no)$"))

    # location step and relay chat: keep these last
    add(MessageHandler(private & filters.TEXT & ~filters.COMMAND, relay.on_text))
    add(MessageHandler(private & filters.PHOTO, relay.on_photo))
    add(MessageHandler(private & filters.LOCATION, relay.on_location))

    app.add_error_handler(on_error)
    app.job_queue.run_repeating(jobs.heartbeat_job, interval=60, first=1, name="heartbeat")
    app.job_queue.run_repeating(jobs.offer_timeout_job, interval=15, first=15, name="offer_timeouts")
    app.job_queue.run_repeating(jobs.cleanup_job, interval=600, first=60, name="cleanup")
    return app


def main() -> None:
    build_app().run_polling(allowed_updates=["message", "callback_query", "chat_join_request"])


if __name__ == "__main__":
    main()
