"""Bot handlers driven with a fake Telegram Bot (no network).

These check our logic and the order of calls, not Telegram itself. The real
end-to-end check is phase 5: test bots + a second account.
"""
import asyncio
import dataclasses
from types import SimpleNamespace

import pytest
from telegram.error import Forbidden

from berlin_nights import gatekeeper, poster

ADMIN, USER = 111, 555


class FakeBot:
    def __init__(self):
        self.calls = []
        self._mid = 1000
        self.blocked = set()
        self.kw = []   # keyword args of each send_message / send_photo, in order

    def _msg(self, chat_id):
        self._mid += 1
        return SimpleNamespace(message_id=self._mid, chat_id=chat_id)

    async def send_message(self, chat_id, text, **kw):
        if chat_id in self.blocked:
            raise Forbidden("bot was blocked by the user")
        self.calls.append(("send", chat_id, text))
        self.kw.append(kw)
        return self._msg(chat_id)

    async def send_photo(self, chat_id, photo, caption=None, **kw):
        if chat_id in self.blocked:
            raise Forbidden("bot was blocked by the user")
        self.calls.append(("photo", chat_id, photo, caption))
        self.kw.append(kw)
        return self._msg(chat_id)

    async def copy_message(self, chat_id, from_chat_id, message_id, **kw):
        self.calls.append(("copy", chat_id, from_chat_id, message_id, kw.get("protect_content")))
        return self._msg(chat_id)

    async def delete_message(self, chat_id, message_id):
        self.calls.append(("delete", chat_id, message_id))

    async def create_chat_invite_link(self, chat_id, **kw):
        self.calls.append(("link", chat_id, kw["name"], kw["member_limit"]))
        return SimpleNamespace(invite_link=f"https://t.me/+fake{kw['name']}")

    async def revoke_chat_invite_link(self, chat_id, link):
        self.calls.append(("revoke", chat_id, link))

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]


class Replies:
    def __init__(self):
        self.texts = []
        self.markups = []
        self.answers = []   # callback_query.answer() texts

    async def __call__(self, text, **kw):
        self.texts.append(text)
        self.markups.append(kw.get("reply_markup"))


def ctx(bot, settings, db, args=None):
    return SimpleNamespace(bot=bot, bot_data={"settings": settings, "db": db}, args=args or [])


def callback(data, user_id, replies):
    async def answer(text=None, **k):
        replies.answers.append(text)

    async def edit_markup(*a, **k):
        pass
    q = SimpleNamespace(data=data, from_user=SimpleNamespace(id=user_id, full_name="Admin"),
                        answer=answer, edit_message_reply_markup=edit_markup,
                        message=SimpleNamespace(reply_text=replies))
    return SimpleNamespace(callback_query=q)


def run(coro):
    return asyncio.run(coro)


def test_full_selfie_flow_deletes_every_copy(settings, db):
    bot, replies = FakeBot(), Replies()
    user = SimpleNamespace(id=USER, full_name="Test User")

    run(gatekeeper.on_consent(callback("consent:yes", USER, replies), ctx(bot, settings, db)))
    assert db.get_app(USER)["status"] == "awaiting_selfie"

    async def reply(text, **kw):
        replies.texts.append(text)
    photo = SimpleNamespace(chat_id=USER, message_id=42, reply_text=reply)
    run(gatekeeper.on_photo(SimpleNamespace(message=photo, effective_user=user), ctx(bot, settings, db)))
    assert db.get_app(USER)["status"] == "pending"
    copies = bot.of("copy")
    assert len(copies) == 1 and copies[0][1] == ADMIN and copies[0][4] is True  # protect_content

    run(gatekeeper.on_review(callback(f"review:approve:{USER}", ADMIN, replies), ctx(bot, settings, db)))
    app = db.get_app(USER)
    assert app["status"] == "approved" and app["invite_sent_at"]
    deleted = {(c[1], c[2]) for c in bot.of("delete")}
    assert (USER, 42) in deleted                  # applicant's original
    assert len(deleted) == 2                      # + the admin copy
    assert db.pop_review_messages(USER) == []
    assert bot.of("link") == [("link", settings.market_chat_id, f"app-{USER}", 1)]

    # a second admin click must not re-decide
    run(gatekeeper.on_review(callback(f"review:reject:{USER}", ADMIN, replies), ctx(bot, settings, db)))
    assert db.get_app(USER)["status"] == "approved"


def test_non_admin_cannot_review(settings, db):
    bot, replies = FakeBot(), Replies()
    db.transition(USER, "pending")
    run(gatekeeper.on_review(callback(f"review:approve:{USER}", 999, replies), ctx(bot, settings, db)))
    assert db.get_app(USER)["status"] == "pending"


def test_invite_revoked_if_user_blocked_bot(settings, db):
    bot = FakeBot()
    bot.blocked.add(USER)
    db.transition(USER, "approved")
    assert run(gatekeeper.send_invite(bot, settings, db, USER)) is False
    assert bot.of("revoke")
    assert db.get_app(USER)["invite_sent_at"] is None


@pytest.mark.parametrize("dry_run", [True, False])
def test_poster_posts_then_reports_empty(settings, db, dry_run):
    s = dataclasses.replace(settings, dry_run=dry_run)
    bot = FakeBot()
    db.add_item(source="s", source_url="https://a/1", caption="<b>hi</b>", status="approved")
    assert run(poster.post_next(bot, s, db)) == "posted"
    target = ADMIN if dry_run else s.channel_id
    assert bot.of("send")[0][1] == target
    assert run(poster.post_next(bot, s, db)) == "empty"
    assert run(poster.post_next(bot, s, db)) == "empty"
    alerts = [c for c in bot.of("send") if "queue is empty" in c[2]]
    assert len(alerts) == 1  # alert once per empty streak


def test_teaser_every_n_posts(settings, db):
    s = dataclasses.replace(settings, dry_run=False, teaser_every=2, teaser_text="Members area: ask here.")
    bot = FakeBot()
    for i in range(3):
        db.add_item(source="s", source_url=f"https://a/{i}", caption=f"post {i}", status="approved")
    results = [run(poster.post_next(bot, s, db)) for _ in range(4)]
    assert results == ["posted", "posted", "teaser", "posted"]


def test_unclean_teaser_is_never_posted(settings, db):
    s = dataclasses.replace(settings, dry_run=False, teaser_every=1, teaser_text="Vapes 10€ DM me")
    assert not poster.teaser_allowed(s)
