"""Settings, read from the environment (.env). Importing this never fails;
each bot calls require(...) at startup for the settings it needs."""

import os

from dotenv import load_dotenv

load_dotenv()


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int = 0) -> int:
    value = _str(name)
    try:
        return int(value) if value else default
    except ValueError:
        return default


def _ids(name: str) -> set[int]:
    out = set()
    for part in _str(name).split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return out


def _bool(name: str, default: bool = False) -> bool:
    value = _str(name).lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on")


# ---- tokens and chats ----
POSTER_BOT_TOKEN = _str("POSTER_BOT_TOKEN")
MENU_BOT_TOKEN = _str("MENU_BOT_TOKEN")
ORDER_BOT_TOKEN = _str("ORDER_BOT_TOKEN")
ORDER_BOT_USERNAME = _str("ORDER_BOT_USERNAME").lstrip("@")
CHANNEL_ID = _int("CHANNEL_ID")
MARKET_CHAT_ID = _int("MARKET_CHAT_ID")
ADMIN_IDS = _ids("ADMIN_IDS")

# ---- behaviour ----
DROP_INTERVAL_MIN = _int("DROP_INTERVAL_MIN", 15)          # menu drops in the private group
POSTER_INTERVAL_MIN = _int("POSTER_INTERVAL_MIN", 120)     # public channel posts
OFFER_TIMEOUT_SEC = _int("OFFER_TIMEOUT_SEC", 180)
CLEANUP_AFTER_HOURS = _int("CLEANUP_AFTER_HOURS", 24)
INVITE_TTL_MIN = _int("INVITE_TTL_MIN", 30)
HEARTBEAT_STALE_SEC = _int("HEARTBEAT_STALE_SEC", 300)
STALE_ORDER_HOURS = _int("STALE_ORDER_HOURS", 6)
MAX_CANCELS_PER_HOUR = _int("MAX_CANCELS_PER_HOUR", 3)
TZ_NAME = _str("TZ_NAME", "Europe/Berlin")
DB_PATH = _str("DB_PATH", "data.db")
DRY_RUN = _bool("DRY_RUN", False)

# Hard rule: vape and nicotine items stay blocked until legal clearance is recorded
# in PROJECT_TRUTH.md. Only then set ALLOW_NICOTINE_ITEMS=1.
ALLOW_NICOTINE_ITEMS = _bool("ALLOW_NICOTINE_ITEMS", False)
BLOCKED_KEYWORDS = [
    k.strip().lower()
    for k in _str(
        "BLOCKED_KEYWORDS",
        "vape,vapes,vaping,nicotine,e-liquid,eliquid,e-cig,e-cigarette,tobacco,cigarette,snus",
    ).split(",")
    if k.strip()
]


def require(*names: str) -> None:
    """Stop with a clear message if a setting is missing or empty."""
    missing = [n for n in names if not globals().get(n)]
    if missing:
        raise SystemExit("Missing or empty settings (check your .env): " + ", ".join(missing))
