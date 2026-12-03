"""Small pure helpers: time, prices, item parsing, delivery windows, blocked words."""

from __future__ import annotations

import re
from datetime import datetime, time, timezone

from src import config

FMT = "%Y-%m-%d %H:%M:%S"

# ---------- time (all stored timestamps are UTC strings) ----------


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def to_s(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(FMT)


def now_s() -> str:
    return to_s(now_utc())


def from_s(value: str) -> datetime:
    return datetime.strptime(value, FMT).replace(tzinfo=timezone.utc)


def local_now() -> datetime:
    """Current time in the business time zone (default Europe/Berlin)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo(config.TZ_NAME))
    except Exception:  # missing tz database: fall back to UTC
        return now_utc()


# ---------- money ----------

MAX_PRICE_CENTS = 100_000  # 1000.00, sanity limit


def money(cents: int) -> str:
    return f"{cents / 100:.2f} EUR"


_ITEM_RE = re.compile(
    r"^\s*(?P<name>.+?)\s*[-–—:|]\s*(?P<price>\d+(?:[.,]\d{1,2})?)\s*(?:€|eur|euro)?\s*$",
    re.IGNORECASE,
)


def parse_price_cents(text: str) -> int | None:
    text = text.strip().replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", text):
        return None
    cents = round(float(text) * 100)
    return cents if 0 < cents <= MAX_PRICE_CENTS else None


def parse_items(text: str, max_items: int = 12, max_name: int = 40):
    """Parse lines like 'Item name - 25' or 'Item: 12,50'.
    Returns (items, bad_lines) where items is a list of (name, price_cents)."""
    items: list[tuple[str, int]] = []
    bad: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _ITEM_RE.match(line)
        cents = parse_price_cents(m.group("price")) if m else None
        name = m.group("name").strip() if m else ""
        if not m or cents is None or not name or len(name) > max_name:
            bad.append(line)
        else:
            items.append((name, cents))
    if len(items) > max_items:
        bad.append(f"(too many items: {len(items)}, maximum is {max_items})")
    return items, bad


# ---------- delivery windows ----------

_WINDOW_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})\s*$")


def _hhmm(h: str, m: str) -> str | None:
    h_i, m_i = int(h), int(m)
    if 0 <= h_i <= 23 and 0 <= m_i <= 59:
        return f"{h_i:02d}:{m_i:02d}"
    return None


def parse_window(text: str):
    """'20:00-04:00' -> ('20:00', '04:00'), or None if invalid. Start and end must differ."""
    m = _WINDOW_RE.match(text or "")
    if not m:
        return None
    start, end = _hhmm(m.group(1), m.group(2)), _hhmm(m.group(3), m.group(4))
    if not start or not end or start == end:
        return None
    return start, end


def _to_time(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def in_window(now: datetime, start: str, end: str) -> bool:
    """True if the clock time of `now` is inside [start, end]. Overnight windows wrap."""
    t = now.time().replace(second=0, microsecond=0)
    s, e = _to_time(start), _to_time(end)
    if s <= e:
        return s <= t <= e
    return t >= s or t <= e


# ---------- hard rule: blocked items ----------


def blocked_keyword(*texts: str) -> str | None:
    """Return the blocked keyword found in the texts, or None. Disabled only when
    ALLOW_NICOTINE_ITEMS=1 (after legal clearance, see PROJECT_TRUTH.md)."""
    if config.ALLOW_NICOTINE_ITEMS:
        return None
    haystack = " ".join(t.lower() for t in texts if t)
    for word in config.BLOCKED_KEYWORDS:
        if word in haystack:
            return word
    return None
