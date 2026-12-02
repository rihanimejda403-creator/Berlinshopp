"""Send text from stdin to the admins on Telegram (used by the chief of staff).

    echo "hello" | python -m berlin_nights.notify [--title "Title"]

Tries the poster bot first and falls back to the gatekeeper bot, so alerts
still arrive when one bot is down or restricted. Long text is split.
"""
from __future__ import annotations

import argparse
import sys

import httpx

from .alerts import quiet_http_logs
from .config import Settings, load_settings
from .telegram_check import ApiError, call

LIMIT = 4000


def chunks(text: str, size: int = LIMIT) -> list[str]:
    parts, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:size])
            line = line[size:]
        if len(current) + len(line) > size:
            parts.append(current)
            current = ""
        current += line
    if current.strip():
        parts.append(current)
    return parts


def send(settings: Settings, client: httpx.Client, text: str) -> bool:
    """True if every admin chat got the message from at least one bot."""
    pieces = chunks(text)
    all_ok = True
    for chat in settings.review_chats:
        delivered = False
        for token in (settings.poster_token, settings.gatekeeper_token):
            if not token:
                continue
            try:
                for piece in pieces:
                    call(client, token, "sendMessage", chat_id=chat, text=piece,
                         disable_web_page_preview=True)
                delivered = True
                break
            except ApiError as e:
                print(f"notify: chat {chat}: {e}", file=sys.stderr)
        all_ok &= delivered
    return all_ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="")
    args = ap.parse_args(argv)
    quiet_http_logs()
    text = sys.stdin.read().strip()
    if not text:
        return 0
    if args.title:
        text = f"{args.title}\n\n{text}"
    with httpx.Client() as client:
        return 0 if send(load_settings(), client, text) else 1


if __name__ == "__main__":
    sys.exit(main())
