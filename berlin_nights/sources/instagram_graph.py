"""Instagram via the official Graph API "Business Discovery" endpoint.

Instagram's terms forbid scraping its website, so this project does not do it
(rule 6). Business Discovery is the sanctioned way to read another account's
public posts. Requirements:
  * your own Instagram Business/Creator account, linked to a Facebook Page
  * a Meta app with instagram_basic access and a long-lived access token
  * the TARGET must also be a Business or Creator account
Only caption text and the permalink are read. Images are never downloaded.
"""
from __future__ import annotations

import re
from datetime import datetime

import httpx

from ..textutil import first_line_title
from .base import Item, SourceError

GRAPH = "https://graph.facebook.com/v21.0"
_USERNAME = re.compile(r"^[A-Za-z0-9._]{1,30}$")


class InstagramSource:
    kind = "instagram"

    def __init__(self, name: str, username: str, token: str, ig_user_id: str, max_items: int = 10):
        username = username.strip().lstrip("@")
        if not _USERNAME.match(username):
            raise SourceError(f"bad Instagram username: {username!r}")
        if not token or not ig_user_id:
            raise SourceError("INSTAGRAM_GRAPH_TOKEN and INSTAGRAM_BUSINESS_ID must be set")
        self.name, self.username = name, username
        self.token, self.ig_user_id, self.max_items = token, ig_user_id, max_items

    def fetch(self, client: httpx.Client, robots=None) -> list[Item]:
        fields = (f"business_discovery.username({self.username})"
                  f"{{media.limit({self.max_items}){{caption,permalink,timestamp,media_type}}}}")
        try:
            r = client.get(f"{GRAPH}/{self.ig_user_id}",
                           params={"fields": fields, "access_token": self.token})
        except httpx.HTTPError as e:
            raise SourceError(f"Instagram API request failed: {type(e).__name__}") from e
        data = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
        if r.status_code != 200:
            msg = (data.get("error") or {}).get("message", f"HTTP {r.status_code}")
            raise SourceError(f"Instagram API error for @{self.username}: {msg}")
        return parse_business_discovery(data, self.name)


def parse_business_discovery(data: dict, source_name: str) -> list[Item]:
    media = ((data.get("business_discovery") or {}).get("media") or {}).get("data") or []
    items: list[Item] = []
    for m in media:
        caption, link = m.get("caption") or "", m.get("permalink")
        if not caption.strip() or not link:
            continue
        published = None
        if m.get("timestamp"):
            # Graph API uses +0000 offsets
            published = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        items.append(Item(source_name=source_name, url=link, text=caption,
                          title=first_line_title(caption), published=published))
    return items
