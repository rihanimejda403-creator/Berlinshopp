"""Settings loader.

All tokens and chat IDs come from an env file (rule 7). Pick the file with
BN_ENV_FILE, e.g. BN_ENV_FILE=.env.test for the test bots and chats (rule 8).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    pass


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    if value is None or value.strip() == "":
        return default
    return int(value)


def _opt_int(value: str | None) -> int | None:
    if value is None or value.strip() == "":
        return None
    return int(value)


def _int_set(value: str | None) -> frozenset[int]:
    if not value:
        return frozenset()
    return frozenset(int(p) for p in value.replace(" ", "").split(",") if p)


def _chat(value: str | None) -> int | str | None:
    """Chat IDs may be numeric (-100...) or a public @handle."""
    if value is None or value.strip() == "":
        return None
    v = value.strip()
    return int(v) if v.lstrip("-").isdigit() else v


@dataclass(frozen=True)
class Settings:
    # bots and chats
    poster_token: str
    gatekeeper_token: str
    channel_id: int | str | None
    market_chat_id: int | None
    admin_ids: frozenset[int]
    admin_chat_id: int | None
    gatekeeper_username: str

    # storage
    db_path: Path

    # poster
    post_interval_min: int
    dry_run: bool
    auto_approve: bool
    teaser_every: int
    teaser_text: str
    channel_signature: str

    # gatekeeper
    require_selfie: bool
    invite_expire_min: int
    invite_cooldown_min: int
    privacy_url: str

    # scraper
    sources_file: Path
    max_item_age_hours: int
    summary_max_chars: int
    http_user_agent: str
    instagram_token: str
    instagram_user_id: str

    # daily report (-1 = off)
    digest_hour: int = 9

    def require(self, *names: str) -> None:
        missing = [n for n in names if getattr(self, n) in (None, "", frozenset())]
        if missing:
            raise ConfigError(f"Missing settings: {', '.join(missing)} (check your env file)")

    @property
    def review_chats(self) -> list[int]:
        """Where applications go: one admin group if set, otherwise each admin's DM."""
        return [self.admin_chat_id] if self.admin_chat_id else sorted(self.admin_ids)


def load_settings(env_file: str | os.PathLike | None = None) -> Settings:
    env_file = env_file or os.getenv("BN_ENV_FILE", ".env")
    load_dotenv(env_file, override=False)
    e = os.environ.get

    return Settings(
        poster_token=e("POSTER_BOT_TOKEN", ""),
        gatekeeper_token=e("GATEKEEPER_BOT_TOKEN", ""),
        channel_id=_chat(e("CHANNEL_ID")),
        market_chat_id=_opt_int(e("MARKET_CHAT_ID")),
        admin_ids=_int_set(e("ADMIN_IDS")),
        admin_chat_id=_opt_int(e("ADMIN_CHAT_ID")),
        gatekeeper_username=e("GATEKEEPER_BOT_USERNAME", "").lstrip("@"),
        db_path=Path(e("DB_PATH", "data/berlin_nights.db")),
        # 144 min = 10 posts a day (section 7: start at 5-10 a day)
        post_interval_min=_int(e("POST_INTERVAL_MIN"), 144),
        dry_run=_bool(e("DRY_RUN"), True),
        auto_approve=_bool(e("AUTO_APPROVE"), False),
        teaser_every=_int(e("TEASER_EVERY_N_POSTS"), 0),
        teaser_text=e("TEASER_TEXT", "Members area: request access here."),
        channel_signature=e("CHANNEL_SIGNATURE", ""),
        require_selfie=_bool(e("REQUIRE_SELFIE"), True),
        invite_expire_min=_int(e("INVITE_EXPIRE_MIN"), 15),
        invite_cooldown_min=_int(e("INVITE_COOLDOWN_MIN"), 10),
        privacy_url=e("PRIVACY_URL", ""),
        sources_file=Path(e("SOURCES_FILE", "sources.toml")),
        max_item_age_hours=_int(e("MAX_ITEM_AGE_HOURS"), 72),
        summary_max_chars=_int(e("SUMMARY_MAX_CHARS"), 400),
        http_user_agent=e("HTTP_USER_AGENT", "BerlinNightsBot/1.0 (+contact via website)"),
        instagram_token=e("INSTAGRAM_GRAPH_TOKEN", ""),
        instagram_user_id=e("INSTAGRAM_BUSINESS_ID", ""),
        digest_hour=_int(e("DIGEST_HOUR"), 9),
    )
