"""Group access (consent, join requests), bans, recovery."""

from src import config
from src.db import repo
from src.order_bot import service
from tests.conftest import callbacks, run

USER = 900
ADMIN = 1


def test_welcome_for_new_user_asks_consent(bot):
    run(service.send_welcome(bot, USER))
    msg = bot.to(USER, "send_message")[0]
    assert "18 or older" in msg["text"] and "photo ID" in msg["text"] and "deleted" in msg["text"]
    assert callbacks(msg["reply_markup"]) == ["consent_yes"]


def test_welcome_for_existing_member_and_banned(bot):
    bot.member_status[USER] = "member"
    run(service.send_welcome(bot, USER))
    assert "You are in the group" in bot.texts_to(USER)[-1]
    repo.ban(USER)
    run(service.send_welcome(bot, USER))
    assert "not available" in bot.texts_to(USER)[-1]


def test_invite_is_a_join_request_link_not_an_open_one(bot):
    run(service.issue_invite(bot, USER))
    call = [kw for m, kw in bot.calls if m == "create_chat_invite_link"][0]
    assert call["chat_id"] == config.MARKET_CHAT_ID
    assert call["creates_join_request"] is True and "member_limit" not in call and call["expire_date"]
    assert "https://t.me/+invite" in bot.texts_to(USER)[-1]
    member = repo.get_member(USER)
    assert member["consented_at"] and member["status"] == "pending"


def test_banned_user_gets_no_invite(bot):
    repo.ban(USER)
    run(service.issue_invite(bot, USER))
    assert not [1 for m, _ in bot.calls if m == "create_chat_invite_link"]


def test_join_request_reaches_admin_with_buttons_and_consent_flag(bot):
    run(service.issue_invite(bot, USER))
    run(service.on_join_request(bot, USER, "Some Name", "somename"))
    msg = bot.to(ADMIN, "send_message")[0]
    assert "Some Name" in msg["text"] and "consent recorded" in msg["text"]
    assert sorted(callbacks(msg["reply_markup"])) == sorted([f"jr_ok:{USER}", f"jr_no:{USER}"])

    run(service.on_join_request(bot, 901, "Stranger", None))      # never used the bot: leaked link
    stranger = bot.to(ADMIN, "send_message")[-1]
    assert "NO consent" in stranger["text"]


def test_join_request_from_banned_user_is_declined_automatically(bot):
    repo.ban(USER)
    run(service.on_join_request(bot, USER, "X", None))
    assert [kw["user_id"] for m, kw in bot.calls if m == "decline_chat_join_request"] == [USER]
    assert not bot.to(ADMIN, "send_message")


def test_only_admins_can_decide_join_requests(bot):
    run(service.issue_invite(bot, USER))
    assert run(service.decide_join(bot, 5, USER, True)) == "Not allowed."
    assert not [1 for m, _ in bot.calls if m == "approve_chat_join_request"]
    assert run(service.decide_join(bot, ADMIN, USER, True)) == "Approved."
    assert [kw["user_id"] for m, kw in bot.calls if m == "approve_chat_join_request"] == [USER]
    assert repo.get_member(USER)["status"] == "approved" and repo.get_member(USER)["joined_at"]
    assert any("approved" in t for t in bot.texts_to(USER))


def test_decline_join_request(bot):
    run(service.issue_invite(bot, USER))
    assert run(service.decide_join(bot, ADMIN, USER, False)) == "Declined."
    assert repo.get_member(USER)["status"] == "declined"
    assert [1 for m, _ in bot.calls if m == "decline_chat_join_request"]


def test_expired_request_is_handled_gracefully(bot):
    async def boom(chat_id, user_id):
        raise RuntimeError("HIDE_REQUESTER_MISSING")

    bot.approve_chat_join_request = boom
    assert "expired" in run(service.decide_join(bot, ADMIN, USER, True))
    assert repo.get_member(USER) is None or repo.get_member(USER)["status"] != "approved"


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


def test_recover_messages_only_consented_unbanned_members(bot):
    for uid in (10, 11, 12, 13):
        repo.upsert_member_consent(uid)
    repo.touch_member_pending(14)                                # no consent: not contacted
    repo.ban(12)
    bot.fail_send_to.add(13)                                     # blocked the bot
    sent, failed = run(service.recover(bot, "https://t.me/+newgroup"))
    assert (sent, failed) == (2, 1)
    assert bot.to(10, "send_message") and bot.to(11, "send_message")
    assert not bot.to(12, "send_message") and not bot.to(14, "send_message")
    assert "https://t.me/+newgroup" in bot.texts_to(10)[-1]


def test_member_counts_and_order_lines(bot):
    repo.upsert_member_consent(10)
    repo.set_member_status(10, "approved")
    repo.touch_member_pending(11)
    assert repo.count_members() == {"approved": 1, "pending": 1}
    from tests.test_order_flow import place_order, world

    _, post = world(bot)
    oid = place_order(bot, post)
    line = service.format_order_line(repo.get_order(oid))
    assert f"#{oid}" in line and "offered" in line and "50.00 EUR" in line
