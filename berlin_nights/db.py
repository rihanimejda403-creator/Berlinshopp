"""SQLite storage.

media_queue    scraped and manual items for the public channel
applications   member vetting: Telegram ID, status and timestamps ONLY (rule 4)
review_messages  where selfie copies / review cards sit, so they can be deleted
kv             small counters for the poster
group_drops    menu drops for the private group (admin-made, product photo file_id)
No selfie, selfie file_id, username or name is ever stored. The only file_ids
kept are product photos an admin sent with /drop (group_drops.photo_file_id).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS media_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,
    source_url      TEXT NOT NULL UNIQUE,
    title           TEXT,
    summary         TEXT,
    caption         TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN
                    ('pending','flagged','approved','posted','skipped','failed')),
    flag_reason     TEXT,
    published_at    TEXT,
    created_at      TEXT NOT NULL,
    posted_at       TEXT,
    post_message_id INTEGER,
    error           TEXT
);
CREATE INDEX IF NOT EXISTS idx_queue_status ON media_queue (status, id);

CREATE TABLE IF NOT EXISTS applications (
    telegram_id     INTEGER PRIMARY KEY,
    status          TEXT NOT NULL CHECK (status IN
                    ('consented','awaiting_selfie','pending','approved','rejected','banned')),
    consented_at    TEXT,
    submitted_at    TEXT,
    decided_at      TEXT,
    decided_by      INTEGER,
    invite_sent_at  TEXT,
    joined_at       TEXT,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_messages (
    telegram_id     INTEGER NOT NULL,
    chat_id         INTEGER NOT NULL,
    message_id      INTEGER NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS group_drops (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    text            TEXT NOT NULL,
    photo_file_id   TEXT,
    status          TEXT NOT NULL CHECK (status IN
                    ('draft','scheduled','sending','posted','discarded','failed')),
    created_by      INTEGER NOT NULL,
    created_at      TEXT NOT NULL,
    approved_by     INTEGER,
    scheduled_at    TEXT,
    posted_at       TEXT,
    message_id      INTEGER,
    error           TEXT
);
CREATE INDEX IF NOT EXISTS idx_drops_status ON group_drops (status, scheduled_at);
"""

APP_FIELDS = {"consented_at", "submitted_at", "decided_at", "decided_by",
              "invite_sent_at", "joined_at"}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ---------------------------------------------------------------- queue
    def add_item(self, *, source: str, source_url: str, caption: str, status: str,
                 title: str | None = None, summary: str | None = None,
                 flag_reason: str | None = None, published_at: str | None = None) -> int | None:
        """Insert an item. Returns its id, or None if source_url is already known."""
        cur = self.conn.execute(
            """INSERT OR IGNORE INTO media_queue
               (source, source_url, title, summary, caption, status, flag_reason,
                published_at, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (source, source_url, title, summary, caption, status, flag_reason,
             published_at, now_iso()),
        )
        return cur.lastrowid if cur.rowcount else None

    def has_url(self, source_url: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM media_queue WHERE source_url=?", (source_url,)).fetchone() is not None

    def get_item(self, item_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM media_queue WHERE id=?", (item_id,)).fetchone()

    def next_approved(self) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM media_queue WHERE status='approved' ORDER BY id LIMIT 1").fetchone()

    def list_items(self, statuses: Iterable[str], limit: int = 20) -> list[sqlite3.Row]:
        statuses = list(statuses)
        marks = ",".join("?" * len(statuses))
        return self.conn.execute(
            f"SELECT * FROM media_queue WHERE status IN ({marks}) ORDER BY id LIMIT ?",
            (*statuses, limit)).fetchall()

    def set_item_status(self, item_id: int, status: str,
                        from_: Iterable[str] | None = None) -> bool:
        if from_ is None:
            cur = self.conn.execute("UPDATE media_queue SET status=? WHERE id=?", (status, item_id))
        else:
            from_ = list(from_)
            marks = ",".join("?" * len(from_))
            cur = self.conn.execute(
                f"UPDATE media_queue SET status=? WHERE id=? AND status IN ({marks})",
                (status, item_id, *from_))
        return cur.rowcount == 1

    def mark_posted(self, item_id: int, message_id: int | None, note: str | None = None) -> None:
        self.conn.execute(
            "UPDATE media_queue SET status='posted', posted_at=?, post_message_id=?, error=? "
            "WHERE id=?", (now_iso(), message_id, note, item_id))

    def mark_failed(self, item_id: int, error: str) -> None:
        self.conn.execute("UPDATE media_queue SET status='failed', error=? WHERE id=?",
                          (error[:500], item_id))

    def queue_counts(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) n FROM media_queue GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}

    # --------------------------------------------------------- applications
    def get_app(self, telegram_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM applications WHERE telegram_id=?", (telegram_id,)).fetchone()

    def transition(self, telegram_id: int, to: str, *, from_: Iterable[str | None] | None = None,
                   **fields) -> bool:
        """Move an application to status `to`.

        from_: allowed current statuses (None in the list = no row yet). Omit to allow any.
        The UPDATE is guarded on the status we read, so two admins pressing
        approve at the same time can't both succeed.
        """
        bad = set(fields) - APP_FIELDS
        if bad:
            raise ValueError(f"unknown application fields: {bad}")
        allowed = None if from_ is None else set(from_)
        now = now_iso()
        existing = self.get_app(telegram_id)

        if existing is None:
            if allowed is not None and None not in allowed:
                return False
            cols = {"telegram_id": telegram_id, "status": to, "updated_at": now, **fields}
            names = ",".join(cols)
            cur = self.conn.execute(
                f"INSERT OR IGNORE INTO applications ({names}) VALUES ({','.join('?' * len(cols))})",
                tuple(cols.values()))
            return cur.rowcount == 1

        if allowed is not None and existing["status"] not in allowed:
            return False
        cols = {"status": to, "updated_at": now, **fields}
        sets = ",".join(f"{k}=?" for k in cols)
        cur = self.conn.execute(
            f"UPDATE applications SET {sets} WHERE telegram_id=? AND status=?",
            (*cols.values(), telegram_id, existing["status"]))
        return cur.rowcount == 1

    def update_app(self, telegram_id: int, **fields) -> None:
        bad = set(fields) - APP_FIELDS
        if bad:
            raise ValueError(f"unknown application fields: {bad}")
        cols = {**fields, "updated_at": now_iso()}
        sets = ",".join(f"{k}=?" for k in cols)
        self.conn.execute(f"UPDATE applications SET {sets} WHERE telegram_id=?",
                          (*cols.values(), telegram_id))

    def delete_app(self, telegram_id: int) -> bool:
        return self.conn.execute(
            "DELETE FROM applications WHERE telegram_id=?", (telegram_id,)).rowcount == 1

    def app_ids(self, status: str) -> list[int]:
        return [r[0] for r in self.conn.execute(
            "SELECT telegram_id FROM applications WHERE status=? ORDER BY telegram_id", (status,))]

    def app_counts(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) n FROM applications GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}

    # ------------------------------------------------------ review messages
    def add_review_message(self, telegram_id: int, chat_id: int, message_id: int) -> None:
        self.conn.execute("INSERT OR IGNORE INTO review_messages VALUES (?,?,?)",
                          (telegram_id, chat_id, message_id))

    def pop_review_messages(self, telegram_id: int) -> list[tuple[int, int]]:
        rows = self.conn.execute(
            "SELECT chat_id, message_id FROM review_messages WHERE telegram_id=?",
            (telegram_id,)).fetchall()
        self.conn.execute("DELETE FROM review_messages WHERE telegram_id=?", (telegram_id,))
        return [(r[0], r[1]) for r in rows]

    def scalar(self, sql: str, *params):
        """First column of the first row (for counts)."""
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------------- kv
    def kv_get(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def kv_set(self, key: str, value: str) -> None:
        self.conn.execute("INSERT INTO kv VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                          (key, value))

    # ---------------------------------------------------------- group drops
    def add_drop(self, *, text: str, created_by: int, photo_file_id: str | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO group_drops (text, photo_file_id, status, created_by, created_at) "
            "VALUES (?,?,'draft',?,?)", (text, photo_file_id, created_by, now_iso()))
        return cur.lastrowid

    def get_drop(self, drop_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM group_drops WHERE id=?", (drop_id,)).fetchone()

    def list_drops(self, limit: int = 15) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM group_drops ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def schedule_drop(self, drop_id: int, when_utc_iso: str, by: int) -> bool:
        cur = self.conn.execute(
            "UPDATE group_drops SET status='scheduled', scheduled_at=?, approved_by=? "
            "WHERE id=? AND status IN ('draft','scheduled','failed')", (when_utc_iso, by, drop_id))
        return cur.rowcount == 1

    def discard_drop(self, drop_id: int) -> bool:
        cur = self.conn.execute(
            "UPDATE group_drops SET status='discarded' "
            "WHERE id=? AND status IN ('draft','scheduled','failed')", (drop_id,))
        return cur.rowcount == 1

    def claim_drop(self, drop_id: int, by: int | None = None) -> bool:
        """Lock a drop for sending. Only one caller (button or scheduler) can win."""
        cur = self.conn.execute(
            "UPDATE group_drops SET status='sending', approved_by=COALESCE(?, approved_by) "
            "WHERE id=? AND status IN ('draft','scheduled','failed')", (by, drop_id))
        return cur.rowcount == 1

    def recover_interrupted_drops(self) -> int:
        """After a restart: drops left in 'sending' may or may not have reached the group.
        Mark them failed so an admin checks the group and re-posts by hand if needed."""
        return self.conn.execute(
            "UPDATE group_drops SET status='failed', "
            "error='interrupted by a restart: check the group before posting again' "
            "WHERE status='sending'").rowcount

    def due_drops(self, now_utc_iso: str) -> list[int]:
        return [r[0] for r in self.conn.execute(
            "SELECT id FROM group_drops WHERE status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at",
            (now_utc_iso,))]

    def mark_drop_posted(self, drop_id: int, message_id: int) -> None:
        self.conn.execute(
            "UPDATE group_drops SET status='posted', posted_at=?, message_id=?, error=NULL WHERE id=?",
            (now_iso(), message_id, drop_id))

    def mark_drop_failed(self, drop_id: int, error: str) -> None:
        self.conn.execute("UPDATE group_drops SET status='failed', error=? WHERE id=?",
                          (error[:500], drop_id))

    # --------------------------------------------------------------- backup
    def backup_to(self, dest: str | Path) -> Path:
        """Consistent online copy (safe while the bots are running)."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(dest))
        try:
            self.conn.backup(target)
        finally:
            target.close()
        return dest
