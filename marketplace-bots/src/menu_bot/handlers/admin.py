"""Menu Drop bot: admin chat. Wizard for new menus, driver registry, menu management.
Only ADMIN_IDS may use it. Everyone else is pointed to the Ordering bot."""

from __future__ import annotations

import functools
import warnings

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from telegram.warnings import PTBUserWarning

from src import config
from src.common import utils
from src.db import repo
from src.menu_bot import rules, service

# The wizard mixes message and button handlers; PTB's per_message warning is informational here.
warnings.filterwarnings("ignore", message=".*per_message.*", category=PTBUserWarning)

TITLE, PHOTO, ITEMS, AREA, DRIVER, BACKUP, WINDOW, CONFIRM = range(8)

HELP = (
    "Menu Drop bot (admin only)\n\n"
    "/newmenu - create a menu step by step\n"
    "/menus - list menus\n"
    "/editmenu <id> title|area|driver|backup|window|items <value> - change a menu\n"
    "/pause <id>, /resume <id>, /deletemenu <id>\n"
    "/adddriver <telegram_id> <name>, /drivers, /removedriver <telegram_id>\n"
    "/status - next drop and health\n"
    "/dropnow - post the next menu now\n\n"
    "Keep wording neutral and non-explicit. Vape and nicotine items are blocked."
)


def is_admin(update) -> bool:
    user = update.effective_user
    return bool(user and user.id in config.ADMIN_IDS)


def admin_only(handler):
    @functools.wraps(handler)
    async def wrapper(update, context):
        if not is_admin(update):
            await _not_admin(update)
            return None
        return await handler(update, context)

    return wrapper


async def _not_admin(update) -> None:
    if update.effective_message:
        link = f"https://t.me/{config.ORDER_BOT_USERNAME}" if config.ORDER_BOT_USERNAME else "the Ordering bot"
        await update.effective_message.reply_text(f"This bot is for admins. To order, use {link}")


# ---------------------------------------------------------------- basic commands

@admin_only
async def start_cmd(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP)


async def fallback(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Any other private message."""
    if is_admin(update):
        await update.message.reply_text("Send /help to see the commands.")
    else:
        await _not_admin(update)


def _driver_name(driver_id) -> str:
    if driver_id is None:
        return "-"
    d = repo.get_driver(driver_id)
    return d["name"] if d else str(driver_id)


def _menu_line(m) -> str:
    items = repo.menu_items(m["id"])
    return (
        f"#{m['id']} [{m['status']}] {m['title']} | {m['area']} | {m['window_start']}-{m['window_end']} | "
        f"driver {_driver_name(m['driver_id'])}, backup {_driver_name(m['backup_driver_id'])} | "
        f"{len(items)} items | last drop {m['last_posted_at'] or 'never'}"
    )


@admin_only
async def menus_cmd(update, context) -> None:
    menus = repo.list_menus()
    if not menus:
        await update.message.reply_text("No menus yet. Create one with /newmenu.")
        return
    await update.message.reply_text("\n".join(_menu_line(m) for m in menus))


def _menu_id_arg(context):
    if context.args and context.args[0].isdigit():
        return int(context.args[0])
    return None


async def _set_status(update, context, status: str, done: str) -> None:
    menu_id = _menu_id_arg(context)
    if menu_id is None:
        await update.message.reply_text("Usage: give the menu id, for example /pause 3")
        return
    ok = repo.set_menu_status(menu_id, status)
    await update.message.reply_text(done.format(id=menu_id) if ok else "Menu not found.")


@admin_only
async def pause_cmd(update, context) -> None:
    await _set_status(update, context, "paused", "Menu #{id} paused.")


@admin_only
async def resume_cmd(update, context) -> None:
    await _set_status(update, context, "active", "Menu #{id} resumed.")


@admin_only
async def delete_cmd(update, context) -> None:
    await _set_status(update, context, "deleted", "Menu #{id} deleted (hidden, orders keep their history).")


# ---------------------------------------------------------------- drivers

@admin_only
async def adddriver_cmd(update, context) -> None:
    args = context.args or []
    if len(args) < 2 or not args[0].lstrip("-").isdigit():
        await update.message.reply_text("Usage: /adddriver <telegram_id> <name>")
        return
    name = " ".join(args[1:])[:40]
    repo.add_driver(int(args[0]), name)
    await update.message.reply_text(
        f"Driver {name} registered. They must open the Ordering bot and press /start once, "
        "then use /online there before menus linked to them are posted."
    )


@admin_only
async def drivers_cmd(update, context) -> None:
    drivers = repo.list_drivers()
    if not drivers:
        await update.message.reply_text("No drivers yet. Use /adddriver <telegram_id> <name>.")
        return
    lines = [
        f"{d['name']} ({d['telegram_id']}) - {d['status']}, {'ready' if d['reachable'] else 'has NOT pressed /start on the Ordering bot'}"
        for d in drivers
    ]
    await update.message.reply_text("\n".join(lines))


@admin_only
async def removedriver_cmd(update, context) -> None:
    arg = (context.args or [""])[0]
    if not arg.lstrip("-").isdigit():
        await update.message.reply_text("Usage: /removedriver <telegram_id>")
        return
    ok = repo.remove_driver(int(arg))
    await update.message.reply_text("Driver removed. Menus linked to them will be skipped." if ok else "Driver not found.")


# ---------------------------------------------------------------- status and manual drop

@admin_only
async def status_cmd(update, context) -> None:
    local = utils.local_now()
    lines = []
    for m in repo.active_menus():
        reason = service.skip_reason(m, local)
        lines.append(f"#{m['id']} {m['title']}: " + (f"skipped ({reason})" if reason else "eligible"))
    age = repo.heartbeat_age(service.ORDER_BOT_NAME)
    if age is None:
        order_state = "never seen (not running?)"
    else:
        order_state = f"last seen {int(age)}s ago" + (" (STALE)" if age > config.HEARTBEAT_STALE_SEC else "")
    next_drop = "unknown"
    try:
        jobs = context.job_queue.get_jobs_by_name("menu_drop")
        if jobs and jobs[0].next_t:
            next_drop = jobs[0].next_t.astimezone(local.tzinfo).strftime("%H:%M:%S")
    except Exception:
        pass
    await update.message.reply_text(
        "Ordering bot: " + order_state + "\nNext drop: " + next_drop + "\n\n" + ("\n".join(lines) or "No active menus.")
    )


@admin_only
async def dropnow_cmd(update, context) -> None:
    result = await service.run_drop(context.bot)
    await update.message.reply_text(f"Drop: {result}")


# ---------------------------------------------------------------- /editmenu

@admin_only
async def editmenu_cmd(update, context) -> None:
    first, _, rest = update.message.text.partition("\n")
    parts = first.split(None, 3)  # /editmenu <id> <field> <value...>
    usage = (
        "Usage:\n/editmenu <id> title <text>\n/editmenu <id> area <text>\n/editmenu <id> driver <telegram_id>\n"
        "/editmenu <id> backup <telegram_id or 0>\n/editmenu <id> window HH:MM-HH:MM\n"
        "/editmenu <id> items  (then the item lines on the next lines)"
    )
    if len(parts) < 3 or not parts[1].isdigit():
        await update.message.reply_text(usage)
        return
    menu_id, field = int(parts[1]), parts[2].lower()
    value = parts[3].strip() if len(parts) > 3 else ""
    if repo.get_menu(menu_id) is None:
        await update.message.reply_text("Menu not found.")
        return

    if field == "title":
        val, err = rules.check_title(value)
        ok = val and repo.update_menu(menu_id, title=val)
    elif field == "area":
        val, err = rules.check_area(value)
        ok = val and repo.update_menu(menu_id, area=val)
    elif field == "window":
        val, err = rules.check_window(value)
        ok = val and repo.update_menu(menu_id, window_start=val[0], window_end=val[1])
    elif field in ("driver", "backup"):
        err, ok = None, False
        if not value.lstrip("-").isdigit():
            err = "Give the driver's Telegram id."
        else:
            did = int(value)
            if field == "backup" and did == 0:
                ok = repo.update_menu(menu_id, backup_driver_id=None)
            elif repo.get_driver(did) is None or not repo.get_driver(did)["active"]:
                err = "That driver is not registered. Use /adddriver first."
            else:
                ok = repo.update_menu(menu_id, **{("driver_id" if field == "driver" else "backup_driver_id"): did})
    elif field == "items":
        val, err = rules.check_items((value + "\n" + rest).strip())
        ok = False
        if val:
            repo.replace_items(menu_id, val)
            ok = True
    else:
        await update.message.reply_text(usage)
        return

    if err:
        await update.message.reply_text(err)
    else:
        await update.message.reply_text("Updated." if ok else "Nothing changed.")


# ---------------------------------------------------------------- /newmenu wizard

async def newmenu_start(update, context) -> int:
    if not is_admin(update):
        await _not_admin(update)
        return ConversationHandler.END
    context.user_data["menu"] = {}
    await update.message.reply_text(
        "New menu, step 1 of 7: send the title. Keep wording neutral and non-explicit. /cancel to stop."
    )
    return TITLE


async def got_title(update, context) -> int:
    val, err = rules.check_title(update.message.text)
    if err:
        await update.message.reply_text(err)
        return TITLE
    context.user_data["menu"]["title"] = val
    await update.message.reply_text("Step 2 of 7: send a photo for the post, or /skip.")
    return PHOTO


async def got_photo(update, context) -> int:
    context.user_data["menu"]["photo_file_id"] = update.message.photo[-1].file_id
    return await _ask_items(update)


async def skip_photo(update, context) -> int:
    context.user_data["menu"]["photo_file_id"] = None
    return await _ask_items(update)


async def _ask_items(update) -> int:
    await update.message.reply_text(
        "Step 3 of 7: send the items, one per line, name and price (EUR), for example:\n"
        "Item name - 25\nOther item - 12.50"
    )
    return ITEMS


async def got_items(update, context) -> int:
    val, err = rules.check_items(update.message.text)
    if err:
        await update.message.reply_text(err)
        return ITEMS
    context.user_data["menu"]["items"] = val
    await update.message.reply_text("Step 4 of 7: delivery area or zone (a district, not a street address).")
    return AREA


async def got_area(update, context) -> int:
    val, err = rules.check_area(update.message.text)
    if err:
        await update.message.reply_text(err)
        return AREA
    context.user_data["menu"]["area"] = val
    drivers = [d for d in repo.list_drivers() if d["reachable"]]
    if not drivers:
        context.user_data.pop("menu", None)
        await update.message.reply_text(
            "No driver is ready. Register one with /adddriver, have them press /start on the Ordering bot, "
            "then run /newmenu again."
        )
        return ConversationHandler.END
    buttons = [[InlineKeyboardButton(d["name"], callback_data=f"drv:{d['telegram_id']}")] for d in drivers]
    await update.message.reply_text("Step 5 of 7: choose the linked driver.", reply_markup=InlineKeyboardMarkup(buttons))
    return DRIVER


async def got_driver(update, context) -> int:
    q = update.callback_query
    await q.answer()
    driver_id = int(q.data.split(":")[1])
    context.user_data["menu"]["driver_id"] = driver_id
    others = [d for d in repo.list_drivers() if d["reachable"] and d["telegram_id"] != driver_id]
    buttons = [[InlineKeyboardButton(d["name"], callback_data=f"bk:{d['telegram_id']}")] for d in others]
    buttons.append([InlineKeyboardButton("No backup driver", callback_data="bk:0")])
    await q.edit_message_text("Step 6 of 7: choose a backup driver (used when the first does not answer).",
                              reply_markup=InlineKeyboardMarkup(buttons))
    return BACKUP


async def got_backup(update, context) -> int:
    q = update.callback_query
    await q.answer()
    backup = int(q.data.split(":")[1])
    context.user_data["menu"]["backup_driver_id"] = backup or None
    await q.edit_message_text(
        "Step 7 of 7: send the hours when this menu may be posted, like 18:00-23:30 or 20:00-04:00 "
        "(Berlin time), or /skip for all day."
    )
    return WINDOW


async def got_window(update, context) -> int:
    val, err = rules.check_window(update.message.text)
    if err:
        await update.message.reply_text(err)
        return WINDOW
    context.user_data["menu"]["window"] = val
    return await _ask_confirm(update, context)


async def skip_window(update, context) -> int:
    context.user_data["menu"]["window"] = ("00:00", "23:59")
    return await _ask_confirm(update, context)


async def _ask_confirm(update, context) -> int:
    m = context.user_data["menu"]
    lines = [f"- {n}: {utils.money(c)}" for n, c in m["items"]]
    text = (
        f"Check the menu:\n\n{m['title']}\nArea: {m['area']}\n"
        f"Hours: {m['window'][0]}-{m['window'][1]}\n"
        f"Driver: {_driver_name(m['driver_id'])}, backup: {_driver_name(m.get('backup_driver_id'))}\n"
        f"Photo: {'yes' if m.get('photo_file_id') else 'no'}\n\n" + "\n".join(lines)
    )
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("Save", callback_data="mn_save"), InlineKeyboardButton("Cancel", callback_data="mn_cancel")]]
    )
    await update.message.reply_text(text, reply_markup=kb)
    return CONFIRM


async def confirm(update, context) -> int:
    q = update.callback_query
    await q.answer()
    m = context.user_data.pop("menu", None)
    if q.data == "mn_cancel" or not m:
        await q.edit_message_text("Cancelled. Nothing was saved.")
        return ConversationHandler.END
    menu_id = repo.create_menu(
        m["title"], m.get("photo_file_id"), m["area"], m["driver_id"], m.get("backup_driver_id"),
        m["window"][0], m["window"][1], m["items"],
    )
    await q.edit_message_text(
        f"Saved as menu #{menu_id}. It joins the rotation and is posted every {config.DROP_INTERVAL_MIN} minutes "
        "while its driver is online."
    )
    return ConversationHandler.END


async def cancel(update, context) -> int:
    context.user_data.pop("menu", None)
    await update.message.reply_text("Cancelled. Nothing was saved.")
    return ConversationHandler.END


def build_handlers():
    private = filters.ChatType.PRIVATE
    text_only = filters.TEXT & ~filters.COMMAND & private
    wizard = ConversationHandler(
        entry_points=[CommandHandler("newmenu", newmenu_start, filters=private)],
        states={
            TITLE: [MessageHandler(text_only, got_title)],
            PHOTO: [MessageHandler(filters.PHOTO & private, got_photo), CommandHandler("skip", skip_photo)],
            ITEMS: [MessageHandler(text_only, got_items)],
            AREA: [MessageHandler(text_only, got_area)],
            DRIVER: [CallbackQueryHandler(got_driver, pattern=r"^drv:-?\d+$")],
            BACKUP: [CallbackQueryHandler(got_backup, pattern=r"^bk:-?\d+$")],
            WINDOW: [MessageHandler(text_only, got_window), CommandHandler("skip", skip_window)],
            CONFIRM: [CallbackQueryHandler(confirm, pattern=r"^mn_(save|cancel)$")],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        conversation_timeout=1800,
        allow_reentry=True,
    )
    return [
        wizard,
        CommandHandler(["start", "help"], start_cmd, filters=private),
        CommandHandler("menus", menus_cmd, filters=private),
        CommandHandler("editmenu", editmenu_cmd, filters=private),
        CommandHandler("pause", pause_cmd, filters=private),
        CommandHandler("resume", resume_cmd, filters=private),
        CommandHandler("deletemenu", delete_cmd, filters=private),
        CommandHandler("adddriver", adddriver_cmd, filters=private),
        CommandHandler("drivers", drivers_cmd, filters=private),
        CommandHandler("removedriver", removedriver_cmd, filters=private),
        CommandHandler("status", status_cmd, filters=private),
        CommandHandler("dropnow", dropnow_cmd, filters=private),
        MessageHandler(private, fallback),  # must stay last
    ]
