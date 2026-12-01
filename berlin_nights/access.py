"""Pure invite/join logic for the gatekeeper (no Telegram calls, easy to test)."""
from __future__ import annotations

from datetime import datetime, timedelta

LINK_PREFIX = "app-"


def link_name(telegram_id: int) -> str:
    """Name stored on each invite link so a join can be matched to its owner."""
    return f"{LINK_PREFIX}{telegram_id}"


def link_owner(name: str | None) -> int | None:
    if not name or not name.startswith(LINK_PREFIX):
        return None
    try:
        return int(name[len(LINK_PREFIX):])
    except ValueError:
        return None


def invite_expiry(now: datetime, minutes: int) -> datetime:
    return now + timedelta(minutes=minutes)


def cooldown_left(last_sent_iso: str | None, now: datetime, minutes: int) -> int:
    """Minutes until another /invite is allowed (0 = allowed now)."""
    if not last_sent_iso:
        return 0
    wait_until = datetime.fromisoformat(last_sent_iso) + timedelta(minutes=minutes)
    if now >= wait_until:
        return 0
    return max(1, int((wait_until - now).total_seconds() // 60) + 1)


def classify_join(*, user_id: int, approved: bool, link_name_: str | None) -> str:
    """Decide what to do when someone joins the marketplace group.

    ok      approved user, own link (or added by an admin)
    kick    joined through a bot link that belongs to someone else, or not approved
    alert   not approved but joined some other way (e.g. admin-made link): tell admins
    """
    owner = link_owner(link_name_)
    if owner is not None:
        return "ok" if (owner == user_id and approved) else "kick"
    if approved:
        return "ok"
    return "alert"
