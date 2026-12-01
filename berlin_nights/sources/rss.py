"""RSS/Atom feeds: the preferred source type (rule 6)."""
from __future__ import annotations

from calendar import timegm
from datetime import datetime, timezone

import feedparser
import httpx

from .base import Item, Robots, get_checked


class RssSource:
    kind = "rss"

    def __init__(self, name: str, url: str, max_items: int = 10):
        self.name, self.url, self.max_items = name, url, max_items

    def fetch(self, client: httpx.Client, robots: Robots) -> list[Item]:
        r = get_checked(client, robots, self.url)
        return parse_feed(r.content, self.name, self.max_items)


def parse_feed(content: bytes | str, name: str, max_items: int = 10) -> list[Item]:
    feed = feedparser.parse(content)
    items: list[Item] = []
    for e in feed.entries[:max_items]:
        link = e.get("link")
        if not link:
            continue
        text = e.get("summary") or e.get("description") or ""
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        published = datetime.fromtimestamp(timegm(stamp), tz=timezone.utc) if stamp else None
        items.append(Item(source_name=name, url=link, text=text,
                          title=(e.get("title") or "").strip() or None, published=published))
    return items
