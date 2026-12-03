"""SQLite connection and schema. WAL mode lets the Menu Drop bot and the Ordering bot
(two processes) use one database. Write transactions start with BEGIN IMMEDIATE and stay short."""

import sqlite3
from contextlib import contextmanager

from src import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS media_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_url TEXT UNIQUE,
    media_url TEXT,
    media_type TEXT DEFAULT 'photo',
    caption TEXT DEFAULT '',
    status TEXT DEFAULT 'queued',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    posted_at TEXT
);

CREATE TABLE IF NOT EXISTS drivers (
    telegram_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'offline',       -- online | offline (set by Ordering bot)
    reachable INTEGER NOT NULL DEFAULT 0,         -- 1 after the driver pressed /start on the Ordering bot
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS menus (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    photo_file_id TEXT,
    area TEXT NOT NULL,
    driver_id INTEGER NOT NULL REFERENCES drivers(telegram_id),
    backup_driver_id INTEGER REFERENCES drivers(telegram_id),
    window_start TEXT NOT NULL DEFAULT '00:00',
    window_end TEXT NOT NULL DEFAULT '23:59',
    status TEXT NOT NULL DEFAULT 'active',        -- active | paused | deleted
    last_posted_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS menu_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    menu_id INTEGER NOT NULL REFERENCES menus(id),
    name TEXT NOT NULL,
    price_cents INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS menu_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    menu_id INTEGER NOT NULL REFERENCES menus(id),
    group_message_id INTEGER,
    has_photo INTEGER NOT NULL DEFAULT 0,
    body TEXT NOT NULL DEFAULT '',
    posted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_at TEXT
);

CREATE TABLE IF NOT EXISTS members (
    telegram_id INTEGER PRIMARY KEY,
    consented_at TEXT,
    joined_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',       -- pending | approved | declined | left | banned
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bans (
    telegram_id INTEGER PRIMARY KEY,
    reason TEXT,
    at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    menu_id INTEGER NOT NULL REFERENCES menus(id),
    post_id INTEGER NOT NULL REFERENCES menu_posts(id),
    customer_id INTEGER NOT NULL,
    driver_id INTEGER REFERENCES drivers(telegram_id),
    status TEXT NOT NULL DEFAULT 'draft',
    draft_stage TEXT DEFAULT 'items',             -- items | location | confirm
    total_cents INTEGER NOT NULL DEFAULT 0,
    area_label TEXT,
    location_lat REAL,
    location_lon REAL,
    location_note TEXT,
    spot_photo_file_id TEXT,
    spot_msg_id INTEGER,                          -- message in the driver chat holding the spot photo
    loc_msg_id INTEGER,                           -- message in the driver chat holding the location pin
    note_msg_id INTEGER,                          -- driver card (holds the address note and status buttons)
    offered_to TEXT,                              -- primary | backup
    offer_expires_at TEXT,
    offer_msg_id INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_at TEXT,
    cleaned_at TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    order_id INTEGER NOT NULL REFERENCES orders(id),
    item_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price_cents INTEGER NOT NULL,
    PRIMARY KEY (order_id, item_id)
);

CREATE TABLE IF NOT EXISTS order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    actor TEXT,
    reason TEXT,
    at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bot_heartbeat (
    bot_name TEXT PRIMARY KEY,
    at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id, status);
CREATE INDEX IF NOT EXISTS idx_orders_driver ON orders(driver_id, status);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_posts_open ON menu_posts(closed_at);
"""


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(config.DB_PATH, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=10000")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA synchronous=NORMAL")
    return c


@contextmanager
def tx(write: bool = True):
    """One short transaction. Write transactions take the write lock up front
    (BEGIN IMMEDIATE), so a read followed by a write cannot hit a lock-upgrade error."""
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield c
        c.execute("COMMIT")
    except BaseException:
        try:
            c.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        c.close()


def init() -> None:
    c = connect()
    try:
        c.executescript(SCHEMA)
    finally:
        c.close()
