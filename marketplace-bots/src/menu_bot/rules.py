"""Validation for admin input (pure functions, no Telegram). Each returns (value, error)."""

from __future__ import annotations

from src.common import utils

MAX_TITLE = 60
MAX_AREA = 60

BLOCKED_MSG = (
    "That wording is blocked: vape and nicotine items are not allowed until legal clearance "
    "is recorded in PROJECT_TRUTH.md. Remove it and try again."
)


def check_title(text: str):
    text = (text or "").strip()
    if not text or len(text) > MAX_TITLE:
        return None, f"Title must be 1 to {MAX_TITLE} characters."
    if utils.blocked_keyword(text):
        return None, BLOCKED_MSG
    return text, None


def check_area(text: str):
    text = (text or "").strip()
    if not text or len(text) > MAX_AREA:
        return None, f"Area must be 1 to {MAX_AREA} characters (a district or zone, not an address)."
    if utils.blocked_keyword(text):
        return None, BLOCKED_MSG
    return text, None


def check_items(text: str):
    items, bad = utils.parse_items(text or "")
    if bad:
        shown = "\n".join(f"- {b}" for b in bad[:8])
        return None, (
            "I could not read these lines (format: Item name - 25 or Item name - 12.50):\n" + shown
        )
    if not items:
        return None, "Send at least one item, one per line, like: Item name - 25"
    if utils.blocked_keyword(*(name for name, _ in items)):
        return None, BLOCKED_MSG
    return items, None


def check_window(text: str):
    parsed = utils.parse_window(text or "")
    if parsed is None:
        return None, "Use the format HH:MM-HH:MM, for example 18:00-23:30 or 20:00-04:00."
    return parsed, None
