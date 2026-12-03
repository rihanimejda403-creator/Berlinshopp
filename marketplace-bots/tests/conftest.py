"""Test setup. If python-telegram-bot is not installed, a tiny stand-in for the two
keyboard classes is registered so the service layer can be tested without it."""

import asyncio
import sys
import types

import pytest

try:
    import telegram  # noqa: F401
except ImportError:  # pragma: no cover
    stub = types.ModuleType("telegram")

    class InlineKeyboardButton:
        def __init__(self, text, callback_data=None, url=None, **kw):
            self.text, self.callback_data, self.url = text, callback_data, url

    class InlineKeyboardMarkup:
        def __init__(self, inline_keyboard):
            self.inline_keyboard = inline_keyboard

    stub.InlineKeyboardButton = InlineKeyboardButton
    stub.InlineKeyboardMarkup = InlineKeyboardMarkup
    sys.modules["telegram"] = stub

from src import config  # noqa: E402
from src.db import repo  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "ADMIN_IDS", {1})
    monkeypatch.setattr(config, "MARKET_CHAT_ID", -100500)
    monkeypatch.setattr(config, "ORDER_BOT_USERNAME", "orders_test_bot")
    monkeypatch.setattr(config, "DRY_RUN", False)
    monkeypatch.setattr(config, "ALLOW_NICOTINE_ITEMS", False)
    repo.init()
    yield


def run(coro):
    return asyncio.run(coro)


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeBot:
    """Records every call. Behaviour can be tuned per test."""

    def __init__(self):
        self.calls = []
        self._mid = 1000
        self.member_status = {}      # user_id -> status string for get_chat_member
        self.fail_send_to = set()    # chat ids that raise on send
        self.fail_edit = False

    def _next(self):
        self._mid += 1
        return self._mid

    def _record(self, method, **kw):
        self.calls.append((method, kw))

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        if chat_id in self.fail_send_to:
            raise RuntimeError("blocked")
        self._record("send_message", chat_id=chat_id, text=text, reply_markup=reply_markup)
        return _Obj(message_id=self._next())

    async def send_photo(self, chat_id, photo, caption=None, reply_markup=None, **kw):
        if chat_id in self.fail_send_to:
            raise RuntimeError("blocked")
        self._record("send_photo", chat_id=chat_id, photo=photo, caption=caption, reply_markup=reply_markup)
        return _Obj(message_id=self._next())

    async def send_location(self, chat_id, latitude, longitude, **kw):
        self._record("send_location", chat_id=chat_id, latitude=latitude, longitude=longitude)
        return _Obj(message_id=self._next())

    async def edit_message_text(self, chat_id=None, message_id=None, text=None, reply_markup=None, **kw):
        if self.fail_edit:
            raise RuntimeError("cannot edit")
        self._record("edit_message_text", chat_id=chat_id, message_id=message_id, text=text, reply_markup=reply_markup)

    async def edit_message_caption(self, chat_id=None, message_id=None, caption=None, reply_markup=None, **kw):
        if self.fail_edit:
            raise RuntimeError("cannot edit")
        self._record("edit_message_caption", chat_id=chat_id, message_id=message_id, caption=caption, reply_markup=reply_markup)

    async def edit_message_reply_markup(self, chat_id=None, message_id=None, reply_markup=None, **kw):
        self._record("edit_message_reply_markup", chat_id=chat_id, message_id=message_id, reply_markup=reply_markup)

    async def delete_message(self, chat_id, message_id):
        self._record("delete_message", chat_id=chat_id, message_id=message_id)

    async def get_chat_member(self, chat_id, user_id):
        status = self.member_status.get(user_id)
        if status is None:
            raise RuntimeError("user not found")
        return _Obj(status=status, is_member=True)

    async def create_chat_invite_link(self, chat_id, **kw):
        self._record("create_chat_invite_link", chat_id=chat_id, **kw)
        return _Obj(invite_link=f"https://t.me/+invite{self._next()}")

    async def approve_chat_join_request(self, chat_id, user_id):
        self._record("approve_chat_join_request", chat_id=chat_id, user_id=user_id)

    async def decline_chat_join_request(self, chat_id, user_id):
        self._record("decline_chat_join_request", chat_id=chat_id, user_id=user_id)

    async def ban_chat_member(self, chat_id, user_id, **kw):
        self._record("ban_chat_member", chat_id=chat_id, user_id=user_id)

    async def unban_chat_member(self, chat_id, user_id, **kw):
        self._record("unban_chat_member", chat_id=chat_id, user_id=user_id)

    # ---- helpers for assertions ----
    def to(self, chat_id, method=None):
        return [kw for m, kw in self.calls if kw.get("chat_id") == chat_id and (method is None or m == method)]

    def texts_to(self, chat_id):
        out = []
        for m, kw in self.calls:
            if kw.get("chat_id") == chat_id:
                out.append(kw.get("text") or kw.get("caption") or "")
        return out

    def last_markup(self, chat_id):
        for m, kw in reversed(self.calls):
            if kw.get("chat_id") == chat_id and kw.get("reply_markup") is not None:
                return kw["reply_markup"]
        return None


def callbacks(markup):
    """All callback_data values in a keyboard."""
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


@pytest.fixture
def bot():
    return FakeBot()
