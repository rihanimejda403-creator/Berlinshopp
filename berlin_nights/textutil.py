"""Text helpers: cleaning scraped text, short summaries, URL normalisation."""
from __future__ import annotations

import html
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TAG = re.compile(r"<[^>]+>")
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_HASHTAG = re.compile(r"(?<!\w)#[\wÀ-ɏ]+")
_WS = re.compile(r"[ \t\r\f\v]+")
_NL = re.compile(r"\n{3,}")
_SENTENCE_END = re.compile(r"[.!?…](?=\s|$)")

_TRACKING = {"fbclid", "gclid", "igshid", "igsh", "mc_cid", "mc_eid", "ref", "ref_src"}


def strip_html(text: str) -> str:
    return html.unescape(_TAG.sub(" ", text or ""))


def clean_text(text: str) -> str:
    """Remove markup, links and hashtags; tidy whitespace."""
    t = strip_html(text)
    t = _URL.sub("", t)
    t = _HASHTAG.sub("", t)
    t = "\n".join(_WS.sub(" ", line).strip() for line in t.splitlines())
    t = _NL.sub("\n\n", t)
    return t.strip()


def summarize(text: str, max_chars: int = 400) -> str:
    """Shorten to whole sentences under max_chars, else cut at a word.

    This is extractive, not a rewrite. Rule 6 asks for a short rewritten
    summary: keep max_chars low and review posts, or plug in an LLM later.
    """
    t = clean_text(text)
    if len(t) <= max_chars:
        return t
    head = t[:max_chars]
    ends = [m.end() for m in _SENTENCE_END.finditer(head)]
    if ends and ends[-1] >= max_chars * 0.4:
        return head[: ends[-1]].strip()
    cut = head.rsplit(" ", 1)[0].rstrip(",;:-–")
    return cut + "…"


def first_line_title(text: str, max_len: int = 90) -> str | None:
    """Use a short first line as the title (common in Telegram/Instagram posts)."""
    for line in clean_text(text).splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= max_len else None
    return None


def normalize_url(url: str) -> str:
    """Canonical form used for duplicate detection."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in _TRACKING]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path,
                       urlencode(query), ""))


def escape(text: str) -> str:
    """Escape for Telegram HTML parse mode."""
    return html.escape(text or "", quote=True)
