"""Scraper skeleton. Fills the media queue; the Poster bot posts from it.

Public-surface rule: only nightlife content (events, club news, street party mood).
Prefer RSS or official APIs. Check each site's terms and robots.txt. Store a short rewritten
caption plus the source link; use only media you have the right to repost.
Run it on a schedule, for example cron:  */30 * * * * cd /opt/berlin-nights && venv/bin/python scraper.py
"""

import httpx
from bs4 import BeautifulSoup

from src.db import repo

SOURCES = [
    # {"name": "example", "url": "https://example.com/events"},
]


def scrape_source(src: dict) -> list[dict]:
    """Return a list of {source_url, media_url, caption}. Adapt per site."""
    html = httpx.get(src["url"], timeout=20, headers={"User-Agent": "Mozilla/5.0"}).text
    soup = BeautifulSoup(html, "html.parser")
    items = []
    # TODO: replace with real selectors for each source, for example:
    # for card in soup.select("article.event"):
    #     items.append({
    #         "source_url": card.select_one("a")["href"],
    #         "media_url": card.select_one("img")["src"],
    #         "caption": card.select_one("h2").get_text(strip=True),
    #     })
    del soup
    return items


def main() -> None:
    repo.init()
    added = 0
    for src in SOURCES:
        try:
            for it in scrape_source(src):
                if repo.add_media(it["source_url"], it["media_url"], it["caption"]):
                    added += 1
        except Exception as e:
            print(f"[{src['name']}] failed: {e}")
    print(f"Added {added} new items. Queue size: {repo.queue_size()}")


if __name__ == "__main__":
    main()
