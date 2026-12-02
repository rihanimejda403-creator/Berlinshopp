"""Regression tests for the fixes from the 2026-12-02 code review."""
from datetime import datetime, timezone
from types import SimpleNamespace

from telegram.constants import ChatType
from telegram.error import TelegramError

from berlin_nights import gatekeeper, scraper
from berlin_nights.scraper import Report, queue_item, run as run_scraper
from berlin_nights.sources import Item
from test_bot_flows import ADMIN, USER, FakeBot, ctx, run

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def test_very_long_title_is_cut_not_fatal(db, settings):
    r = Report()
    queue_item(db, Item("Feed", "https://a/long", "Short text.", title="T" * 5000), settings, now=NOW, report=r)
    row = db.list_items(("pending",))[0]
    assert r.added == 1 and len(row["title"]) <= scraper.MAX_TITLE


def test_one_bad_item_does_not_stop_the_run(db, settings, monkeypatch):
    real = scraper.build_caption

    def caption(**kw):
        if kw["source_url"].endswith("/bad"):
            raise ValueError("caption too long")
        return real(**kw)
    monkeypatch.setattr(scraper, "build_caption", caption)
    src = SimpleNamespace(name="Feed", fetch=lambda client, robots: [
        Item("Feed", "https://a/bad", "x"), Item("Feed", "https://a/good", "Open air on Sunday.")])
    report = run_scraper(settings, db, [src], client=None)
    assert report.added == 1 and len(report.errors) == 1 and "/bad" in report.errors[0]


class LinkFailBot(FakeBot):
    async def get_chat_member(self, chat_id, user_id):
        raise TelegramError("user not found")

    async def create_chat_invite_link(self, chat_id, **kw):
        raise TelegramError("not enough rights to manage chat invite link")


def test_invite_failure_tells_user_and_admins(settings, db):
    bot, replies = LinkFailBot(), []

    async def reply(text, **kw):
        replies.append(text)
    db.transition(USER, "approved")
    update = SimpleNamespace(effective_chat=SimpleNamespace(type=ChatType.PRIVATE),
                             effective_user=SimpleNamespace(id=USER),
                             message=SimpleNamespace(reply_text=reply))
    run(gatekeeper.cmd_invite(update, ctx(bot, settings, db)))
    assert replies and "Couldn't create a link" in replies[0]
    admin_msgs = [c for c in bot.of("send") if c[1] == ADMIN]
    assert admin_msgs and "Invite users" in admin_msgs[0][2]
    assert db.get_app(USER)["invite_sent_at"] is None


def test_interrupted_drop_is_marked_failed_on_restart(db):
    drop_id = db.add_drop(text="Friday menu", created_by=ADMIN)
    assert db.claim_drop(drop_id)            # status 'sending', then the process dies
    assert db.recover_interrupted_drops() == 1
    row = db.get_drop(drop_id)
    assert row["status"] == "failed" and "interrupted" in row["error"]
    assert db.recover_interrupted_drops() == 0
