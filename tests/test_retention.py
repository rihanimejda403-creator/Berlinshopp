from datetime import datetime, timedelta, timezone

from berlin_nights.retention import purge_old

NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)


def test_only_old_rejected_and_unfinished_requests_are_deleted(db):
    for tid, status in [(1, "rejected"), (2, "awaiting_selfie"), (3, "approved"), (4, "banned"), (5, "rejected")]:
        db.transition(tid, status)
    old = (NOW - timedelta(days=120)).isoformat()
    db.conn.execute("UPDATE applications SET updated_at=? WHERE telegram_id IN (1,2,3,4)", (old,))
    assert purge_old(db, NOW, 90) == 2
    assert {r[0] for r in db.conn.execute("SELECT telegram_id FROM applications")} == {3, 4, 5}
