import dataclasses
from datetime import datetime, timedelta, timezone

from berlin_nights.scraper import Report, queue_item
from berlin_nights.sources import Item
from berlin_nights.sources.instagram_graph import parse_business_discovery
from berlin_nights.sources.rss import parse_feed
from berlin_nights.sources.telegram_public import parse_channel_html

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def test_duplicate_url_is_ignored(db):
    kw = dict(source="s", caption="c", status="pending")
    assert db.add_item(source_url="https://a/1", **kw) is not None
    assert db.add_item(source_url="https://a/1", **kw) is None


def test_queue_item_statuses(db, settings):
    r = Report()
    queue_item(db, Item("Src", "https://a/clean", "Open air on Sunday."), settings, now=NOW, report=r)
    queue_item(db, Item("Src", "https://a/dirty", "Free vodka shots for everyone"), settings, now=NOW, report=r)
    queue_item(db, Item("Src", "https://a/clean/?utm_source=x", "Same post again."), settings, now=NOW, report=r)
    assert (r.added, r.flagged, r.duplicates) == (2, 1, 1)
    statuses = {row["source_url"]: row["status"] for row in db.list_items(("pending", "flagged"))}
    assert statuses == {"https://a/clean": "pending", "https://a/dirty": "flagged"}


def test_auto_approve_and_age_limit(db, settings):
    s = dataclasses.replace(settings, auto_approve=True)
    r = Report()
    queue_item(db, Item("Src", "https://a/new", "Rave tonight."), s, now=NOW, report=r)
    queue_item(db, Item("Src", "https://a/old", "Old news.", published=NOW - timedelta(days=10)),
               s, now=NOW, report=r)
    assert r.too_old == 1
    assert db.next_approved()["source_url"] == "https://a/new"


def test_parse_telegram_preview(fixtures):
    items = parse_channel_html((fixtures / "tme_channel.html").read_text(), "Test channel")
    assert [i.url for i in items] == ["https://t.me/testchannel/101", "https://t.me/testchannel/103"]
    assert items[0].title == "Open air this Sunday"
    assert "Treptower Park" in items[0].text
    assert items[0].published.year == 2026


def test_parse_rss(fixtures):
    items = parse_feed((fixtures / "feed.xml").read_bytes(), "Feed")
    assert len(items) == 2 and items[0].title == "Club opens new floor"
    assert items[0].published.tzinfo is not None


def test_parse_instagram_business_discovery():
    data = {"business_discovery": {"media": {"data": [
        {"caption": "Friday line-up\nDoors 23h #techno", "permalink": "https://www.instagram.com/p/abc/",
         "timestamp": "2026-11-30T20:00:00+0000", "media_type": "IMAGE"},
        {"caption": "", "permalink": "https://www.instagram.com/p/def/", "timestamp": "2026-11-29T20:00:00+0000"},
    ]}}}
    items = parse_business_discovery(data, "IG")
    assert len(items) == 1 and items[0].title == "Friday line-up"


def test_application_transitions_are_guarded(db):
    assert db.transition(5, "awaiting_selfie", from_=(None,))
    assert not db.transition(5, "awaiting_selfie", from_=(None,))   # already exists
    assert db.transition(5, "pending", from_=("awaiting_selfie",))
    assert db.transition(5, "approved", from_=("pending",))
    assert not db.transition(5, "rejected", from_=("pending",))     # second admin click
    assert db.app_ids("approved") == [5]
