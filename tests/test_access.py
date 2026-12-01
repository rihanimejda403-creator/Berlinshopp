from datetime import datetime, timezone

from berlin_nights.access import classify_join, cooldown_left, link_name, link_owner

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def test_link_name_roundtrip():
    assert link_owner(link_name(123456789)) == 123456789
    assert len(link_name(9_999_999_999_999)) <= 32  # Telegram limit for link names
    assert link_owner("manual link") is None and link_owner(None) is None


def test_cooldown():
    assert cooldown_left(None, NOW, 10) == 0
    assert cooldown_left("2026-12-01T11:55:00+00:00", NOW, 10) == 6
    assert cooldown_left("2026-12-01T11:00:00+00:00", NOW, 10) == 0


def test_classify_join():
    assert classify_join(user_id=1, approved=True, link_name_="app-1") == "ok"
    assert classify_join(user_id=2, approved=False, link_name_="app-1") == "kick"   # leaked link
    assert classify_join(user_id=2, approved=True, link_name_="app-1") == "kick"    # someone else's link
    assert classify_join(user_id=3, approved=True, link_name_=None) == "ok"         # added by admin
    assert classify_join(user_id=4, approved=False, link_name_="admin link") == "alert"
