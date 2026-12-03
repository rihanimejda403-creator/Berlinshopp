from datetime import datetime, timezone

from src import config
from src.common import utils
from src.order_bot import states


def test_parse_items_ok_and_bad():
    items, bad = utils.parse_items("Item A - 25\nItem B: 12,50\nT-Shirt - 30 EUR\n\n")
    assert items == [("Item A", 2500), ("Item B", 1250), ("T-Shirt", 3000)]
    assert bad == []
    items, bad = utils.parse_items("no price here\nName - 0\nName - abc")
    assert items == [] and len(bad) == 3


def test_parse_items_limits():
    _, bad = utils.parse_items("\n".join(f"Item {i} - 1" for i in range(13)))
    assert any("too many" in b for b in bad)
    _, bad = utils.parse_items("x" * 41 + " - 5")
    assert bad


def test_parse_window_and_in_window():
    assert utils.parse_window("20:00-04:00") == ("20:00", "04:00")
    assert utils.parse_window("9:05 - 17:30") == ("09:05", "17:30")
    assert utils.parse_window("10:00-10:00") is None
    assert utils.parse_window("25:00-26:00") is None
    assert utils.parse_window("nonsense") is None

    def at(h, m):
        return datetime(2026, 12, 3, h, m, tzinfo=timezone.utc)

    assert utils.in_window(at(12, 0), "09:00", "17:00")
    assert not utils.in_window(at(18, 0), "09:00", "17:00")
    # overnight window wraps past midnight
    assert utils.in_window(at(23, 30), "20:00", "04:00")
    assert utils.in_window(at(2, 0), "20:00", "04:00")
    assert not utils.in_window(at(12, 0), "20:00", "04:00")


def test_blocked_keywords(monkeypatch):
    assert utils.blocked_keyword("Fruit Vape 20mg") == "vape"
    assert utils.blocked_keyword("Nicotine pouches") == "nicotine"
    assert utils.blocked_keyword("Hot sauce liqueur", "Black shirt") is None
    monkeypatch.setattr(config, "ALLOW_NICOTINE_ITEMS", True)
    assert utils.blocked_keyword("Fruit Vape 20mg") is None


def test_state_machine():
    ok = states.can_transition
    assert ok("draft", "submitted")
    assert ok("submitted", "offered")
    assert ok("offered", "offered")            # re-offer to backup
    assert ok("offered", "accepted")
    assert ok("accepted", "spot_photo_requested")
    assert ok("spot_photo_requested", "photo_received")
    assert ok("spot_photo_requested", "on_the_way")
    assert ok("photo_received", "on_the_way")
    assert ok("on_the_way", "arrived")
    assert ok("arrived", "delivered")
    # cannot skip steps
    assert not ok("draft", "offered")
    assert not ok("on_the_way", "delivered")   # ID check step requires arrival first
    assert not ok("offered", "on_the_way")
    # endings from any live state, nothing out of a terminal state
    for s in ("draft", "submitted", "offered", "accepted", "arrived"):
        for end in ("cancelled", "expired", "failed"):
            assert ok(s, end)
    for t in ("delivered", "cancelled", "expired", "failed"):
        assert not ok(t, "cancelled")
        assert not ok(t, "draft")
    assert not ok("bogus", "cancelled")
