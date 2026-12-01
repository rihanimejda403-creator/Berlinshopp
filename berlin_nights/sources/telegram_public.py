"""Public Telegram CHANNELS via the official web preview, https://t.me/s/<handle>.

Only public channels have this preview. Groups (even public ones) do not, and
reading a group would need a logged-in user account (Telethon), which this
project does not use.

Only text posts are taken. Photos and videos are never downloaded or reposted;
the caption links back to the original post instead (rule 6).
"""
from __future__ import annotations

import re
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from ..textutil import first_line_title
from .base import Item, Robots, SourceError, get_checked

_HANDLE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


class TelegramChannelSource:
    kind = "telegram"

    def __init__(self, name: str, channel: str, max_items: int = 10):
        channel = channel.strip().lstrip("@").removeprefix("https://t.me/").strip("/")
        if not _HANDLE.match(channel):
            raise SourceError(f"not a public channel handle: {channel!r}")
        self.name, self.channel, self.max_items = name, channel, max_items

    def fetch(self, client: httpx.Client, robots: Robots) -> list[Item]:
        r = get_checked(client, robots, f"https://t.me/s/{self.channel}")
        items = parse_channel_html(r.text, self.name)
        if not items and "tgme_channel_info" not in r.text:
            raise SourceError(f"t.me/s/{self.channel} has no public preview (is it a group or private?)")
        return items[-self.max_items:]


def parse_channel_html(html: str, source_name: str) -> list[Item]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[Item] = []
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        text_el = msg.select_one(".tgme_widget_message_text")
        if text_el is None:
            continue  # media-only post: nothing we can summarise
        for br in text_el.find_all("br"):
            br.replace_with("\n")
        text = text_el.get_text()
        post = msg["data-post"]  # "<channel>/<id>"
        published = None
        time_el = msg.select_one("time[datetime]")
        if time_el is not None:
            try:
                published = datetime.fromisoformat(time_el["datetime"])
            except ValueError:
                pass
        items.append(Item(source_name=source_name, url=f"https://t.me/{post}", text=text,
                          title=first_line_title(text), published=published))
    return items
