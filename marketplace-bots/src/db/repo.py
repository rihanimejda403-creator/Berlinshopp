"""All SQL for the marketplace in one place.

Table ownership (see SPEC_MARKET_BOT.md A1/A5). Do not write to another bot's tables:
  Menu Drop bot : menus, menu_items, menu_posts, drivers (registry: add/remove)
  Ordering bot  : orders, order_items, order_events, members, bans, drivers (status, reachable)
  Poster bot    : media_queue
  Both bots     : bot_heartbeat, kv
"""

from __future__ import annotations

import logging

from src.common import utils
from src.db.core import init, tx  # noqa: F401  (init re-exported)
from src.order_bot import states

log = logging.getLogger("repo")

MAX_QTY = 10

ALLOWED_ORDER_FIELDS = {
    "driver_id", "draft_stage", "total_cents", "area_label",
    "location_lat", "location_lon", "location_note",
    "spot_photo_file_id", "spot_msg_id", "loc_msg_id", "note_msg_id",
    "offered_to", "offer_expires_at", "offer_msg_id",
}

_TERMINAL_SQL = ",".join(f"'{s}'" for s in sorted(states.TERMINAL))
_RELAY_SQL = ",".join(f"'{s}'" for s in sorted(states.RELAY))


# =====================================================================
# media queue (Poster bot)
# =====================================================================

def add_media(source_url: str, media_url: str, caption: str, media_type: str = "photo") -> bool:
    """Returns False if the item already exists (duplicate by source_url)."""
    with tx() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO media_queue (source_url, media_url, caption, media_type) VALUES (?,?,?,?)",
            (source_url, media_url, caption, media_type),
        )
        return cur.rowcount == 1


def next_media():
    with tx(write=False) as c:
        return c.execute("SELECT * FROM media_queue WHERE status='queued' ORDER BY id LIMIT 1").fetchone()


def mark_media(item_id: int, status: str) -> None:
    with tx() as c:
        c.execute("UPDATE media_queue SET status=?, posted_at=CURRENT_TIMESTAMP WHERE id=?", (status, item_id))


def queue_size() -> int:
    with tx(write=False) as c:
        return c.execute("SELECT COUNT(*) FROM media_queue WHERE status='queued'").fetchone()[0]


# =====================================================================
# heartbeat and key-value
# =====================================================================

def beat(bot_name: str) -> None:
    with tx() as c:
        c.execute("INSERT OR REPLACE INTO bot_heartbeat (bot_name, at) VALUES (?,?)", (bot_name, utils.now_s()))


def heartbeat_age(bot_name: str) -> float | None:
    """Seconds since the last heartbeat, or None if the bot never wrote one."""
    with tx(write=False) as c:
        row = c.execute("SELECT at FROM bot_heartbeat WHERE bot_name=?", (bot_name,)).fetchone()
    if row is None:
        return None
    return (utils.now_utc() - utils.from_s(row["at"])).total_seconds()


def kv_get(key: str, default: str | None = None) -> str | None:
    with tx(write=False) as c:
        row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def kv_set(key: str, value: str) -> None:
    with tx() as c:
        c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?,?)", (key, value))


def kv_del(key: str) -> None:
    with tx() as c:
        c.execute("DELETE FROM kv WHERE key=?", (key,))


# =====================================================================
# drivers
# =====================================================================

def add_driver(telegram_id: int, name: str) -> None:
    """Menu Drop bot registry. Re-adding reactivates a removed driver."""
    with tx() as c:
        c.execute(
            "INSERT INTO drivers (telegram_id, name) VALUES (?,?) "
            "ON CONFLICT(telegram_id) DO UPDATE SET name=excluded.name, active=1",
            (telegram_id, name),
        )


def remove_driver(telegram_id: int) -> bool:
    with tx() as c:
        cur = c.execute("UPDATE drivers SET active=0, status='offline' WHERE telegram_id=? AND active=1", (telegram_id,))
        return cur.rowcount == 1


def get_driver(telegram_id: int):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM drivers WHERE telegram_id=?", (telegram_id,)).fetchone()


def list_drivers(active_only: bool = True):
    with tx(write=False) as c:
        sql = "SELECT * FROM drivers" + (" WHERE active=1" if active_only else "") + " ORDER BY name"
        return c.execute(sql).fetchall()


def set_driver_reachable(telegram_id: int) -> None:
    with tx() as c:
        c.execute("UPDATE drivers SET reachable=1 WHERE telegram_id=?", (telegram_id,))


def set_driver_status(telegram_id: int, status: str) -> bool:
    if status not in ("online", "offline"):
        raise ValueError(status)
    with tx() as c:
        cur = c.execute("UPDATE drivers SET status=? WHERE telegram_id=? AND active=1", (status, telegram_id))
        return cur.rowcount == 1


def driver_available(telegram_id: int | None) -> bool:
    """Active, reachable (pressed /start on the Ordering bot) and online."""
    if telegram_id is None:
        return False
    d = get_driver(telegram_id)
    return bool(d and d["active"] and d["reachable"] and d["status"] == "online")


# =====================================================================
# menus, items, posts (Menu Drop bot)
# =====================================================================

def create_menu(title, photo_file_id, area, driver_id, backup_driver_id, window_start, window_end, items) -> int:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO menus (title, photo_file_id, area, driver_id, backup_driver_id, window_start, window_end) "
            "VALUES (?,?,?,?,?,?,?)",
            (title, photo_file_id, area, driver_id, backup_driver_id, window_start, window_end),
        )
        menu_id = cur.lastrowid
        _insert_items(c, menu_id, items)
        return menu_id


def _insert_items(c, menu_id: int, items) -> None:
    for pos, (name, cents) in enumerate(items):
        c.execute(
            "INSERT INTO menu_items (menu_id, name, price_cents, position) VALUES (?,?,?,?)",
            (menu_id, name, cents, pos),
        )


def replace_items(menu_id: int, items) -> None:
    """Old items are deactivated (orders keep their own snapshot), new ones inserted."""
    with tx() as c:
        c.execute("UPDATE menu_items SET active=0 WHERE menu_id=?", (menu_id,))
        _insert_items(c, menu_id, items)


def get_menu(menu_id: int):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM menus WHERE id=?", (menu_id,)).fetchone()


def list_menus(include_deleted: bool = False):
    with tx(write=False) as c:
        sql = "SELECT * FROM menus" + ("" if include_deleted else " WHERE status!='deleted'") + " ORDER BY id"
        return c.execute(sql).fetchall()


def active_menus():
    with tx(write=False) as c:
        return c.execute("SELECT * FROM menus WHERE status='active' ORDER BY id").fetchall()


def menu_items(menu_id: int):
    with tx(write=False) as c:
        return c.execute(
            "SELECT * FROM menu_items WHERE menu_id=? AND active=1 ORDER BY position, id", (menu_id,)
        ).fetchall()


MENU_EDITABLE = {"title", "photo_file_id", "area", "driver_id", "backup_driver_id", "window_start", "window_end"}


def update_menu(menu_id: int, **fields) -> bool:
    for key in fields:
        if key not in MENU_EDITABLE:
            raise ValueError(key)
    if not fields:
        return False
    cols = ", ".join(f"{k}=?" for k in fields)
    with tx() as c:
        cur = c.execute(f"UPDATE menus SET {cols} WHERE id=? AND status!='deleted'", (*fields.values(), menu_id))
        return cur.rowcount == 1


def set_menu_status(menu_id: int, status: str) -> bool:
    if status not in ("active", "paused", "deleted"):
        raise ValueError(status)
    with tx() as c:
        cur = c.execute("UPDATE menus SET status=? WHERE id=? AND status!='deleted'", (status, menu_id))
        return cur.rowcount == 1


def mark_menu_posted(menu_id: int) -> None:
    with tx() as c:
        c.execute("UPDATE menus SET last_posted_at=? WHERE id=?", (utils.now_s(), menu_id))


def create_post(menu_id: int, body: str, has_photo: bool) -> int:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO menu_posts (menu_id, body, has_photo) VALUES (?,?,?)", (menu_id, body, int(has_photo))
        )
        return cur.lastrowid


def set_post_message(post_id: int, message_id: int) -> None:
    with tx() as c:
        c.execute("UPDATE menu_posts SET group_message_id=? WHERE id=?", (message_id, post_id))


def delete_post(post_id: int) -> None:
    """Only for a post whose Telegram message failed to send."""
    with tx() as c:
        c.execute("DELETE FROM menu_posts WHERE id=? AND group_message_id IS NULL", (post_id,))


def get_post(post_id: int):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM menu_posts WHERE id=?", (post_id,)).fetchone()


def open_posts(exclude_id: int | None = None):
    with tx(write=False) as c:
        return c.execute(
            "SELECT * FROM menu_posts WHERE closed_at IS NULL AND group_message_id IS NOT NULL AND id != ? ORDER BY id",
            (exclude_id or 0,),
        ).fetchall()


def close_post(post_id: int) -> None:
    with tx() as c:
        c.execute("UPDATE menu_posts SET closed_at=? WHERE id=? AND closed_at IS NULL", (utils.now_s(), post_id))


# =====================================================================
# members and bans (Ordering bot)
# =====================================================================

def get_member(telegram_id: int):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM members WHERE telegram_id=?", (telegram_id,)).fetchone()


def upsert_member_consent(telegram_id: int) -> None:
    with tx() as c:
        c.execute(
            "INSERT INTO members (telegram_id, consented_at) VALUES (?,?) "
            "ON CONFLICT(telegram_id) DO UPDATE SET consented_at=COALESCE(consented_at, excluded.consented_at)",
            (telegram_id, utils.now_s()),
        )


def touch_member_pending(telegram_id: int) -> None:
    with tx() as c:
        c.execute("INSERT OR IGNORE INTO members (telegram_id) VALUES (?)", (telegram_id,))


def set_member_status(telegram_id: int, status: str) -> None:
    joined = utils.now_s() if status == "approved" else None
    with tx() as c:
        c.execute("INSERT OR IGNORE INTO members (telegram_id) VALUES (?)", (telegram_id,))
        c.execute(
            "UPDATE members SET status=?, joined_at=COALESCE(?, joined_at) WHERE telegram_id=?",
            (status, joined, telegram_id),
        )


def ensure_member(telegram_id: int) -> None:
    """A user who is in the group but has no row (e.g. added by an admin) becomes 'approved'."""
    with tx() as c:
        c.execute(
            "INSERT OR IGNORE INTO members (telegram_id, status, joined_at) VALUES (?, 'approved', ?)",
            (telegram_id, utils.now_s()),
        )


def count_members() -> dict:
    with tx(write=False) as c:
        rows = c.execute("SELECT status, COUNT(*) AS n FROM members GROUP BY status").fetchall()
    return {r["status"]: r["n"] for r in rows}


def recover_targets() -> list[int]:
    """Everyone who consented through the bot and is not banned or declined."""
    with tx(write=False) as c:
        rows = c.execute(
            "SELECT telegram_id FROM members WHERE consented_at IS NOT NULL AND status IN ('pending','approved','left') "
            "AND telegram_id NOT IN (SELECT telegram_id FROM bans) ORDER BY telegram_id"
        ).fetchall()
    return [r["telegram_id"] for r in rows]


def ban(telegram_id: int, reason: str = "") -> None:
    with tx() as c:
        c.execute("INSERT OR REPLACE INTO bans (telegram_id, reason) VALUES (?,?)", (telegram_id, reason))
        c.execute("INSERT OR IGNORE INTO members (telegram_id) VALUES (?)", (telegram_id,))
        c.execute("UPDATE members SET status='banned' WHERE telegram_id=?", (telegram_id,))


def unban(telegram_id: int) -> bool:
    with tx() as c:
        cur = c.execute("DELETE FROM bans WHERE telegram_id=?", (telegram_id,))
        c.execute("UPDATE members SET status='left' WHERE telegram_id=? AND status='banned'", (telegram_id,))
        return cur.rowcount == 1


def is_banned(telegram_id: int) -> bool:
    with tx(write=False) as c:
        return c.execute("SELECT 1 FROM bans WHERE telegram_id=?", (telegram_id,)).fetchone() is not None


# =====================================================================
# orders (Ordering bot)
# =====================================================================

def get_order(order_id: int):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


def order_lines(order_id: int):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY item_id", (order_id,)).fetchall()


def order_total(order_id: int) -> int:
    with tx(write=False) as c:
        return c.execute(
            "SELECT COALESCE(SUM(quantity*price_cents),0) FROM order_items WHERE order_id=?", (order_id,)
        ).fetchone()[0]


def _event(c, order_id, from_status, to_status, actor, reason=None) -> None:
    c.execute(
        "INSERT INTO order_events (order_id, from_status, to_status, actor, reason) VALUES (?,?,?,?,?)",
        (order_id, from_status, to_status, actor, reason),
    )


def _move(c, order_id, to, actor, reason=None, expected_from=None, expected_driver=None, fields=None):
    """Compare-and-set status change inside an open write transaction.
    Returns the updated row, or None if nothing was applied (wrong state, wrong driver,
    invalid transition). Duplicate button taps therefore apply at most once."""
    row = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if row is None:
        return None
    current = row["status"]
    if expected_from is not None:
        allowed = {expected_from} if isinstance(expected_from, str) else set(expected_from)
        if current not in allowed:
            return None
    if expected_driver is not None and row["driver_id"] != expected_driver:
        return None
    if not states.can_transition(current, to):
        log.warning("Rejected transition %s -> %s for order %s", current, to, order_id)
        return None
    sets = {"status": to, "updated_at": utils.now_s()}
    if to in states.TERMINAL:
        sets["closed_at"] = utils.now_s()
    for key, value in (fields or {}).items():
        if key not in ALLOWED_ORDER_FIELDS:
            raise ValueError(f"field not allowed: {key}")
        sets[key] = value
    cols = ", ".join(f"{k}=?" for k in sets)
    c.execute(f"UPDATE orders SET {cols} WHERE id=?", (*sets.values(), order_id))
    _event(c, order_id, current, to, actor, reason)
    return c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


def transition(order_id, to, actor, reason=None, expected_from=None, expected_driver=None, fields=None):
    with tx() as c:
        return _move(c, order_id, to, actor, reason, expected_from, expected_driver, fields)


def set_order_fields(order_id: int, **fields) -> None:
    """Update data columns without changing the status."""
    for key in fields:
        if key not in ALLOWED_ORDER_FIELDS:
            raise ValueError(f"field not allowed: {key}")
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with tx() as c:
        c.execute(f"UPDATE orders SET {cols}, updated_at=? WHERE id=?", (*fields.values(), utils.now_s(), order_id))


def create_or_get_draft(post_id: int, customer_id: int):
    """Returns (kind, order). kind: created | existing | busy | closed.
    One open order per customer; an unfinished draft from another post is replaced."""
    with tx() as c:
        post = c.execute("SELECT * FROM menu_posts WHERE id=?", (post_id,)).fetchone()
        if post is None or post["closed_at"] is not None:
            return "closed", None
        menu = c.execute("SELECT * FROM menus WHERE id=?", (post["menu_id"],)).fetchone()
        open_row = c.execute(
            f"SELECT * FROM orders WHERE customer_id=? AND status NOT IN ({_TERMINAL_SQL}) ORDER BY id DESC LIMIT 1",
            (customer_id,),
        ).fetchone()
        if open_row is not None:
            if open_row["status"] != states.DRAFT:
                return "busy", open_row
            if open_row["post_id"] == post_id:
                return "existing", open_row
            _move(c, open_row["id"], states.CANCELLED, f"customer:{customer_id}", "replaced_draft")
        cur = c.execute(
            "INSERT INTO orders (menu_id, post_id, customer_id, area_label) VALUES (?,?,?,?)",
            (menu["id"], post_id, customer_id, menu["area"]),
        )
        order_id = cur.lastrowid
        _event(c, order_id, None, states.DRAFT, f"customer:{customer_id}")
        return "created", c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


def picker_rows(order_id: int):
    """Active items of the order's menu with the current quantity in this order."""
    with tx(write=False) as c:
        return c.execute(
            "SELECT i.id AS item_id, i.name, i.price_cents, COALESCE(oi.quantity,0) AS qty "
            "FROM orders o JOIN menu_items i ON i.menu_id=o.menu_id AND i.active=1 "
            "LEFT JOIN order_items oi ON oi.order_id=o.id AND oi.item_id=i.id "
            "WHERE o.id=? ORDER BY i.position, i.id",
            (order_id,),
        ).fetchall()


def bump_item_qty(order_id: int, item_id: int, delta: int):
    """Atomically change one line. Returns the new quantity, or None if not editable."""
    with tx() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if o is None or o["status"] != states.DRAFT or o["draft_stage"] != "items":
            return None
        item = c.execute(
            "SELECT * FROM menu_items WHERE id=? AND menu_id=? AND active=1", (item_id, o["menu_id"])
        ).fetchone()
        if item is None:
            return None
        row = c.execute("SELECT quantity FROM order_items WHERE order_id=? AND item_id=?", (order_id, item_id)).fetchone()
        qty = max(0, min(MAX_QTY, (row["quantity"] if row else 0) + delta))
        if qty == 0:
            c.execute("DELETE FROM order_items WHERE order_id=? AND item_id=?", (order_id, item_id))
        else:
            c.execute(
                "INSERT INTO order_items (order_id, item_id, name, quantity, price_cents) VALUES (?,?,?,?,?) "
                "ON CONFLICT(order_id, item_id) DO UPDATE SET quantity=excluded.quantity",
                (order_id, item_id, item["name"], qty, item["price_cents"]),
            )
        return qty


def set_draft_stage(order_id: int, expected: str, new: str) -> bool:
    with tx() as c:
        cur = c.execute(
            "UPDATE orders SET draft_stage=?, updated_at=? WHERE id=? AND status='draft' AND draft_stage=?",
            (new, utils.now_s(), order_id, expected),
        )
        return cur.rowcount == 1


def save_location(order_id: int, lat, lon, note) -> bool:
    with tx() as c:
        cur = c.execute(
            "UPDATE orders SET location_lat=?, location_lon=?, location_note=?, draft_stage='confirm', updated_at=? "
            "WHERE id=? AND status='draft' AND draft_stage='location'",
            (lat, lon, note, utils.now_s(), order_id),
        )
        return cur.rowcount == 1


def submit_order(order_id: int, customer_id: int):
    """draft (confirm stage) -> submitted. The total is computed here, never taken from the client."""
    with tx() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if o is None or o["customer_id"] != customer_id or o["status"] != states.DRAFT or o["draft_stage"] != "confirm":
            return None
        total = c.execute(
            "SELECT COALESCE(SUM(quantity*price_cents),0) FROM order_items WHERE order_id=?", (order_id,)
        ).fetchone()[0]
        if total <= 0:
            return None
        return _move(c, order_id, states.SUBMITTED, f"customer:{customer_id}", fields={"total_cents": total})


def offer_order(order_id: int, driver_id: int, offered_to: str, expires_s: str):
    return transition(
        order_id, states.OFFERED, "system", f"offer_{offered_to}",
        expected_from=(states.SUBMITTED, states.OFFERED),
        fields={"driver_id": driver_id, "offered_to": offered_to, "offer_expires_at": expires_s, "offer_msg_id": None},
    )


def draft_for_customer(customer_id: int):
    with tx(write=False) as c:
        return c.execute(
            "SELECT * FROM orders WHERE customer_id=? AND status='draft' ORDER BY id DESC LIMIT 1", (customer_id,)
        ).fetchone()


def open_order_for_customer(customer_id: int):
    with tx(write=False) as c:
        return c.execute(
            f"SELECT * FROM orders WHERE customer_id=? AND status NOT IN ({_TERMINAL_SQL}) ORDER BY id DESC LIMIT 1",
            (customer_id,),
        ).fetchone()


def relay_order_for_customer(customer_id: int):
    with tx(write=False) as c:
        return c.execute(
            f"SELECT * FROM orders WHERE customer_id=? AND status IN ({_RELAY_SQL}) ORDER BY id DESC LIMIT 1",
            (customer_id,),
        ).fetchone()


def relay_orders_for_driver(driver_id: int):
    with tx(write=False) as c:
        return c.execute(
            f"SELECT * FROM orders WHERE driver_id=? AND status IN ({_RELAY_SQL}) ORDER BY id DESC", (driver_id,)
        ).fetchall()


def set_focus(driver_id: int, order_id: int) -> None:
    kv_set(f"focus:{driver_id}", str(order_id))


def driver_target_order(driver_id: int):
    """The order a driver's chat messages go to: the focused one, else the newest active one."""
    orders = relay_orders_for_driver(driver_id)
    if not orders:
        return None
    focus = kv_get(f"focus:{driver_id}")
    if focus and focus.isdigit():
        for o in orders:
            if o["id"] == int(focus):
                return o
    return orders[0]


def list_open_orders():
    with tx(write=False) as c:
        return c.execute(
            f"SELECT * FROM orders WHERE status NOT IN ({_TERMINAL_SQL}) ORDER BY id"
        ).fetchall()


def expired_offers(now_s: str):
    with tx(write=False) as c:
        return c.execute(
            "SELECT * FROM orders WHERE status='offered' AND offer_expires_at IS NOT NULL AND offer_expires_at<=?",
            (now_s,),
        ).fetchall()


def stale_drafts(cutoff_s: str):
    with tx(write=False) as c:
        return c.execute("SELECT * FROM orders WHERE status='draft' AND created_at<=?", (cutoff_s,)).fetchall()


def stale_orders(cutoff_s: str):
    """Non-draft, non-terminal orders with no activity since the cutoff."""
    with tx(write=False) as c:
        return c.execute(
            f"SELECT * FROM orders WHERE status NOT IN ({_TERMINAL_SQL}) AND status!='draft' AND updated_at<=?",
            (cutoff_s,),
        ).fetchall()


def orders_to_scrub(cutoff_s: str):
    with tx(write=False) as c:
        return c.execute(
            "SELECT * FROM orders WHERE closed_at IS NOT NULL AND closed_at<=? AND cleaned_at IS NULL", (cutoff_s,)
        ).fetchall()


def scrub_order(order_id: int) -> None:
    """Remove location, address note, spot photo reference and message ids. Keeps id, menu,
    total, timestamps and status."""
    with tx() as c:
        c.execute(
            "UPDATE orders SET location_lat=NULL, location_lon=NULL, location_note=NULL, spot_photo_file_id=NULL, "
            "spot_msg_id=NULL, loc_msg_id=NULL, note_msg_id=NULL, cleaned_at=? WHERE id=?",
            (utils.now_s(), order_id),
        )


def recent_customer_cancels(customer_id: int, since_s: str) -> int:
    """Cancellations by the customer after the order was submitted (draft cancels do not count)."""
    with tx(write=False) as c:
        return c.execute(
            "SELECT COUNT(*) FROM order_events e JOIN orders o ON o.id=e.order_id "
            "WHERE o.customer_id=? AND e.to_status='cancelled' AND e.from_status!='draft' "
            "AND e.actor LIKE 'customer:%' AND e.at>=?",
            (customer_id, since_s),
        ).fetchone()[0]
