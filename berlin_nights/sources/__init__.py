"""Scraper sources and the sources.toml loader."""
from __future__ import annotations

import tomllib
from pathlib import Path

from ..config import Settings
from .base import Item, Robots, SourceError
from .instagram_graph import InstagramSource
from .rss import RssSource
from .telegram_public import TelegramChannelSource

__all__ = ["Item", "Robots", "SourceError", "load_sources"]


def load_sources(path: Path, settings: Settings) -> list:
    """Read sources.toml. Each [[source]] needs type, name and its own key."""
    if not path.exists():
        raise SourceError(f"{path} not found (copy sources.example.toml)")
    with open(path, "rb") as f:
        raw = tomllib.load(f).get("source", [])
    sources = []
    for s in raw:
        if not s.get("enabled", True):
            continue
        kind, name, n = s.get("type"), s.get("name"), int(s.get("max_items", 10))
        if not name:
            raise SourceError(f"source without a name: {s}")
        if kind == "rss":
            sources.append(RssSource(name, s["url"], n))
        elif kind == "telegram":
            sources.append(TelegramChannelSource(name, s["channel"], n))
        elif kind == "instagram":
            sources.append(InstagramSource(name, s["username"], settings.instagram_token,
                                           settings.instagram_user_id, n))
        else:
            raise SourceError(f"unknown source type {kind!r} for {name}")
    return sources
