"""Bans and admin member counts. Group access (consent, join requests) is the gatekeeper
bot's job and lives in the root berlin_nights package, untouched here."""

from src.db import repo
from src.order_bot import service
from tests.conftest import run

USER = 900
ADMIN = 1


def test_welcome_for_existing_member_and_banned(bot):
    bot.member_status[USER] = "member"
    run(service.send_welcome(bot, USER))
    assert "You are in the group" in bot.texts_to(USER)[-1]
    repo.ban(USER)
    run(service.send_welcome(bot, USER))
    assert "not available" in bot.texts_to(USER)[-1]


def test_welcome_for_non_member_points_to_gatekeeper(bot):
    run(service.send_welcome(bot, USER))
    assert "gatekeeper" in bot.texts_to(USER)[-1].lower()


def test_ban_cancels_open_order_and_removes_from_group(bot):
    from tests.test_order_flow import place_order, world

    _, post = world(bot)
    oid = place_order(bot, post)
    out = run(service.ban_user(bot, 777, "leaked link"))
    assert "banned" in out
    assert repo.is_banned(777) and repo.get_order(oid)["status"] == "cancelled"
    assert [kw["user_id"] for m, kw in bot.calls if m == "ban_chat_member"] == [777]
    run(service.begin_order(bot, 777, post))
    assert "not available" in bot.texts_to(777)[-1]
    assert "unbanned" in run(service.unban_user(bot, 777))
    assert "not banned" in run(service.unban_user(bot, 777))


def test_member_counts_and_order_lines(bot):
    repo.ensure_member(10)
    assert repo.count_members() == {"approved": 1}
    from tests.test_order_flow import place_order, world

    _, post = world(bot)
    oid = place_order(bot, post)
    line = service.format_order_line(repo.get_order(oid))
    assert f"#{oid}" in line and "offered" in line and "50.00 EUR" in line
