"""Menu Drop bot entry point:  python -m src.menu_bot.main"""

import logging

from telegram.ext import Application

from src import config
from src.db import repo
from src.menu_bot.handlers import admin
from src.menu_bot.jobs.heartbeat import heartbeat_job
from src.menu_bot.jobs.menu_drop import menu_drop_job

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("menu_bot")


async def on_error(update, context) -> None:
    log.error("Unhandled error", exc_info=context.error)


def build_app() -> Application:
    config.require("MENU_BOT_TOKEN", "MARKET_CHAT_ID", "ADMIN_IDS", "ORDER_BOT_USERNAME")
    repo.init()
    app = Application.builder().token(config.MENU_BOT_TOKEN).build()
    for handler in admin.build_handlers():
        app.add_handler(handler)
    app.add_error_handler(on_error)
    app.job_queue.run_repeating(heartbeat_job, interval=60, first=1, name="heartbeat")
    app.job_queue.run_repeating(
        menu_drop_job, interval=config.DROP_INTERVAL_MIN * 60, first=15, name="menu_drop"
    )
    return app


def main() -> None:
    if config.DRY_RUN:
        log.warning("DRY_RUN is on: menus are logged, not posted")
    build_app().run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
