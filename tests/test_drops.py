"""Menu drops (gatekeeper -> private group) and the poster's review buttons."""
from datetime import datetime, timezone
from types import SimpleNamespace

from telegram.constants import ChatType

from berlin_nights import content_filter, drops, gatekeeper, poster
from test_bot_flows import ADMIN, USER, FakeBot, Replies, callback, ctx, run


def private_update(user_id, *, text=None, caption=None, photo_id=None, deleted=None):
    async def reply(t, **kw):
        pass

    async def delete():
        if deleted is not None:
            deleted.append(True)
    msg = SimpleNamespace(chat_id=user_id, message_id=77, text=text, caption=caption,
                          photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id=photo_id)]
                          if photo_id else None,
                          reply_text=reply, delete=delete)
    return SimpleNamespace(message=msg, effective_user=SimpleNamespace(id=user_id, full_name="X"),
                           effective_chat=SimpleNamespace(id=user_id, type=ChatType.PRIVATE))


# ------------------------------------------------------------------ filter
def test_group_filter_allows_products_blocks_explicit_and_drugs():
    assert content_filter.check_group("New vapes and latex outfits, 25€, ID check at delivery") == []
    assert content_filter.check_group("Fresh nudes inside")[0].startswith("explicit")
    assert content_filter.check_group("we have mdma")[0].startswith("drugs")


# --------------------------------------------------------------- time parse
NOW = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)   # 19:00 in Berlin (CET)


def test_parse_when_today_tomorrow_and_invalid():
    assert drops.parse_when("21:30", NOW) == datetime(2026, 12, 1, 20, 30, tzinfo=timezone.utc)
    assert drops.parse_when("08:00", NOW) == datetime(2026, 12, 2, 7, 0, tzinfo=timezone.utc)
    assert drops.parse_when("2026-12-24 20:00", NOW) == datetime(2026, 12, 24, 19, 0, tzinfo=timezone.utc)
    assert drops.parse_when("2026-11-01 20:00", NOW) is None   # in the past
    assert drops.parse_when("soon", NOW) is None


# ------------------------------------------------------------------- db
def test_drop_can_only_be_claimed_once(db):
    d = db.add_drop(text="menu", created_by=ADMIN)
    assert db.claim_drop(d, ADMIN) is True
    assert db.claim_drop(d, ADMIN) is False
    assert db.discard_drop(d) is False


def test_due_drops_only_returns_past_schedules(db):
    a = db.add_drop(text="a", created_by=ADMIN)
    b = db.add_drop(text="b", created_by=ADMIN)
    db.schedule_drop(a, "2026-12-01T10:00:00+00:00", ADMIN)
    db.schedule_drop(b, "2026-12-01T20:00:00+00:00", ADMIN)
    assert db.due_drops("2026-12-01T12:00:00+00:00") == [a]


# --------------------------------------------------------- gatekeeper flow
def test_admin_drop_photo_is_saved_as_draft_not_treated_as_selfie(settings, db):
    bot, deleted = FakeBot(), []
    upd = private_update(ADMIN, caption="/drop Friday menu: harness tops", photo_id="BIG", deleted=deleted)
    run(gatekeeper.on_photo(upd, ctx(bot, settings, db)))

    row = db.list_drops()[0]
    assert row["status"] == "draft" and row["photo_file_id"] == "BIG"
    assert row["text"] == "Friday menu: harness tops"
    assert not deleted                       # not the selfie path
    assert db.get_app(ADMIN) is None         # no application created
    assert not bot.of("copy")                # nothing copied to review chats
    assert bot.of("photo")[0][1] == ADMIN    # preview went to the admin, not the group


def test_non_admin_drop_caption_still_goes_through_selfie_rules(settings, db):
    bot, deleted = FakeBot(), []
    upd = private_update(USER, caption="/drop hi", photo_id="BIG", deleted=deleted)
    run(gatekeeper.on_photo(upd, ctx(bot, settings, db)))
    assert db.list_drops() == []
    assert deleted                           # photo deleted, nothing stored


def test_blocked_text_is_not_saved(settings, db):
    bot = FakeBot()
    run(drops.cmd_drop(private_update(ADMIN, text="/drop xxx content"), ctx(bot, settings, db)))
    assert db.list_drops() == []
    assert "rule 10" in bot.of("send")[0][2]


def test_post_button_posts_once_to_group_with_protect_content(settings, db):
    bot, replies = FakeBot(), Replies()
    d = db.add_drop(text="Saturday menu", created_by=ADMIN, photo_file_id="BIG")
    run(drops.on_drop_button(callback(f"drop:post:{d}", ADMIN, replies), ctx(bot, settings, db)))
    photos = bot.of("photo")
    assert photos == [("photo", settings.market_chat_id, "BIG", "Saturday menu")]
    assert bot.kw[0]["protect_content"] is True
    row = db.get_drop(d)
    assert row["status"] == "posted" and row["message_id"] and row["approved_by"] == ADMIN

    run(drops.on_drop_button(callback(f"drop:post:{d}", ADMIN, replies), ctx(bot, settings, db)))
    assert len(bot.of("photo")) == 1         # second click does nothing


def test_non_admin_cannot_post_drop(settings, db):
    bot, replies = FakeBot(), Replies()
    d = db.add_drop(text="menu", created_by=ADMIN)
    run(drops.on_drop_button(callback(f"drop:post:{d}", USER, replies), ctx(bot, settings, db)))
    assert db.get_drop(d)["status"] == "draft"
    assert not bot.calls


def test_failed_post_is_marked_failed(settings, db):
    bot = FakeBot()
    bot.blocked.add(settings.market_chat_id)
    d = db.add_drop(text="menu", created_by=ADMIN)
    assert run(drops.post_drop(bot, settings, db, d)) == "failed"
    assert db.get_drop(d)["status"] == "failed"


def test_drop_job_posts_due_scheduled_drops(settings, db):
    bot = FakeBot()
    d = db.add_drop(text="menu", created_by=ADMIN)
    db.schedule_drop(d, "2000-01-01T00:00:00+00:00", ADMIN)
    later = db.add_drop(text="later", created_by=ADMIN)
    db.schedule_drop(later, "2999-01-01T00:00:00+00:00", ADMIN)
    run(drops.drop_job(ctx(bot, settings, db)))
    assert db.get_drop(d)["status"] == "posted"
    assert db.get_drop(later)["status"] == "scheduled"
    assert ("send", settings.market_chat_id, "menu") in bot.calls


# ------------------------------------------------------ poster review buttons
def test_review_buttons_approve_then_show_next(settings, db):
    bot, replies = FakeBot(), Replies()
    a = db.add_item(source="s", source_url="https://a/1", caption="one", status="pending")
    b = db.add_item(source="s", source_url="https://a/2", caption="two", status="flagged",
                    flag_reason="alcohol: wine")
    run(poster.on_review_button(callback(f"queue:approve:{a}", ADMIN, replies), ctx(bot, settings, db)))
    assert db.get_item(a)["status"] == "approved"
    assert f"#{b}" in replies.texts[-1] and "FLAGGED" in replies.texts[-1]   # next card
    assert replies.markups[-1] is not None

    run(poster.on_review_button(callback(f"queue:skip:{b}", ADMIN, replies), ctx(bot, settings, db)))
    assert db.get_item(b)["status"] == "skipped"
    assert replies.texts[-1].startswith("Nothing left")

    # pressing an old button again changes nothing
    run(poster.on_review_button(callback(f"queue:skip:{a}", ADMIN, replies), ctx(bot, settings, db)))
    assert db.get_item(a)["status"] == "approved"
    assert replies.answers[-1] == "Already decided."


def test_non_admin_cannot_press_review_buttons(settings, db):
    bot, replies = FakeBot(), Replies()
    a = db.add_item(source="s", source_url="https://a/1", caption="one", status="pending")
    run(poster.on_review_button(callback(f"queue:approve:{a}", USER, replies), ctx(bot, settings, db)))
    assert db.get_item(a)["status"] == "pending"
