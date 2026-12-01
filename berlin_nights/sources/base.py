"""Common types for scraper sources, plus robots.txt checking (rule 6)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

log = logging.getLogger(__name__)


class SourceError(RuntimeError):
    pass


@dataclass
class Item:
    source_name: str
    url: str            # link back to the original post (always shown in the caption)
    text: str           # raw text; only a short summary of it is stored
    title: str | None = None
    published: datetime | None = None


class Robots:
    """Caches robots.txt per host for one scraper run."""

    def __init__(self, client: httpx.Client, user_agent: str):
        self.client = client
        self.user_agent = user_agent
        self._cache: dict[str, RobotFileParser | bool] = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._cache:
            self._cache[host] = self._load(host)
        rp = self._cache[host]
        if isinstance(rp, bool):
            return rp
        return rp.can_fetch(self.user_agent, url)

    def _load(self, host: str) -> RobotFileParser | bool:
        try:
            r = self.client.get(f"{host}/robots.txt")
        except httpx.HTTPError as e:
            raise SourceError(f"robots.txt for {host} unreachable: {e}") from e
        if r.status_code in (401, 403) or r.status_code >= 500:
            log.warning("robots.txt for %s returned %s: treating as disallowed", host, r.status_code)
            return False
        if r.status_code >= 400:
            return True  # no robots.txt = no restrictions
        rp = RobotFileParser()
        rp.parse(r.text.splitlines())
        return rp


def get_checked(client: httpx.Client, robots: Robots, url: str, **kw) -> httpx.Response:
    if not robots.allowed(url):
        raise SourceError(f"robots.txt disallows {url}")
    try:
        r = client.get(url, **kw)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"GET {url} failed: {e}") from e
    return r
