import dataclasses
import gzip
from datetime import datetime, timedelta, timezone

from berlin_nights import digest, poster
from berlin_nights.digest import build_digest
from test_bot_flows import ADMIN, FakeBot, run

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)


def test_digest_all_good(db, settings, tmp_path):
    s = dataclasses.replace(settings, dry_run=False)
    db.add_item(source="s", source_url="https://a/1", caption="c", status="approved")
    db.kv_set("scraper_last_run", (NOW - timedelta(minutes=20)).isoformat())
    db.kv_set("scraper_last_result", "added 3, flagged 0, errors 0")
    backups = tmp_path / "backups"
    backups.mkdir()
    with gzip.open(backups / "berlin_nights-20261202-0317.db.gz", "wb") as f:
        f.write(b"x")
    text = build_digest(db, s, NOW, backup_dir=backups)
    assert "LIVE" in text and "Ready to post: 1" in text
    assert "All good" in text


def test_digest_lists_what_needs_attention(db, settings, tmp_path):
    db.add_item(source="s", source_url="https://a/1", caption="c", status="flagged", flag_reason="alcohol: gin")
    db.transition(5, "pending")
    drop = db.add_drop(text="menu", created_by=ADMIN)
    db.claim_drop(drop)
    db.mark_drop_failed(drop, "boom")
    db.kv_set("scraper_last_result", "added 0, flagged 0, errors 2")
    text = build_digest(db, settings, NOW, backup_dir=tmp_path / "none")
    needs = text.split("Needs you", 1)[1]
    for expected in ("/review", "membership request", "failed drop", "Scraper hasn't run",
                     "No backup", "scraper run had errors"):
        assert expected in needs, expected
    assert "All good" not in text


def test_digest_counts_only_last_24h(db, settings, tmp_path):
    item = db.add_item(source="s", source_url="https://a/1", caption="c", status="approved")
    db.mark_posted(item, 1)
    db.conn.execute("UPDATE media_queue SET posted_at=? WHERE id=?",
                    ((NOW - timedelta(days=2)).isoformat(), item))
    text = build_digest(db, settings, NOW, backup_dir=tmp_path)
    assert "Posted (24 h): 0" in text


def test_daily_job_is_scheduled_and_can_be_turned_off(settings, db):
    app = poster.build_app(dataclasses.replace(settings, digest_hour=9), db)
    assert app.job_queue.get_jobs_by_name("digest")
    app = poster.build_app(dataclasses.replace(settings, digest_hour=-1), db)
    assert not app.job_queue.get_jobs_by_name("digest")


def test_send_digest_goes_to_admins(settings, db):
    bot = FakeBot()
    run(digest.send_digest(bot, settings, db))
    sent = bot.of("send")
    assert len(sent) == 1 and sent[0][1] == ADMIN and "Daily report" in sent[0][2]
