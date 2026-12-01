"""Fixed caption template for channel posts (Telegram HTML).

    <b>Title</b>

    Short summary.

    Source: <a href="...">Source name</a>
    Signature

An optional LLM rewrite step can be added later in `summarize_fn`.
"""
from __future__ import annotations

from typing import Callable

from .textutil import escape, summarize

MAX_MESSAGE = 4096


def build_caption(*, summary: str, source_name: str, source_url: str,
                  title: str | None = None, signature: str = "") -> str:
    parts: list[str] = []
    if title:
        parts.append(f"<b>{escape(title)}</b>")
    if summary:
        parts.append(escape(summary))
    parts.append(f'Source: <a href="{escape(source_url)}">{escape(source_name)}</a>')
    caption = "\n\n".join(parts)
    if signature:
        caption += "\n" + escape(signature)
    if len(caption) > MAX_MESSAGE:
        raise ValueError("caption too long; lower SUMMARY_MAX_CHARS")
    return caption


def make_summary(text: str, *, title: str | None, max_chars: int,
                 summarize_fn: Callable[[str, int], str] = summarize) -> str:
    summary = summarize_fn(text, max_chars)
    # avoid repeating the title as the first line of the summary
    if title and summary.startswith(title):
        summary = summary[len(title):].lstrip(" \n:-–")
    return summary
