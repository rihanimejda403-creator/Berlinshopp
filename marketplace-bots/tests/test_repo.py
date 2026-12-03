import threading

from src import config
from src.common import utils
from src.db import repo


def make_menu(items=(("Item A", 2500), ("Item B", 1250)), driver=500, backup=None):
    repo.add_driver(driver, "Driver")
    if backup:
        repo.add_driver(backup, "Backup")
    return repo.create_menu("Menu", None, "Mitte", driver, backup, "00:00", "23:59", list(items))


def make_post(menu_id):
    pid = repo.create_post(menu_id, "body", False)
    repo.set_post_message(pid, 77)
    return pid


def test_heartbeat_and_kv():
    assert repo.heartbeat_age("order_bot") is None
    repo.beat("order_bot")
    assert repo.heartbeat_age("order_bot") < 5
    assert repo.kv_get("x") is None
    repo.kv_set("x", "1")
    assert repo.kv_get("x") == "1"
    repo.kv_del("x")
    assert repo.kv_get("x", "d") == "d"


def test_driver_availability():
    repo.add_driver(500, "D")
    assert not repo.driver_available(500)          # not reachable, offline
    repo.set_driver_reachable(500)
    assert not repo.driver_available(500)          # still offline
    repo.set_driver_status(500, "online")
    assert repo.driver_available(500)
    repo.remove_driver(500)
    assert not repo.driver_available(500)
    assert not repo.driver_available(None)


def test_media_queue_dedupes():
    assert repo.add_media("http://a", "http://a.jpg", "cap")
    assert not repo.add_media("http://a", "http://a.jpg", "cap")
    assert repo.queue_size() == 1
    item = repo.next_media()
    repo.mark_media(item["id"], "posted")
    assert repo.queue_size() == 0


def test_draft_rules_one_open_order():
    m1, m2 = make_menu(), make_menu(driver=501)
    p1, p2 = make_post(m1), make_post(m2)
    kind, o = repo.create_or_get_draft(p1, 10)
    assert kind == "created"
    kind, again = repo.create_or_get_draft(p1, 10)
    assert kind == "existing" and again["id"] == o["id"]
    # new post: the old draft is replaced
    kind, o2 = repo.create_or_get_draft(p2, 10)
    assert kind == "created" and o2["id"] != o["id"]
    assert repo.get_order(o["id"])["status"] == "cancelled"
    # a submitted order blocks a new one
    rows = repo.picker_rows(o2["id"])
    repo.bump_item_qty(o2["id"], rows[0]["item_id"], 1)
    repo.set_draft_stage(o2["id"], "items", "location")
    repo.save_location(o2["id"], None, None, "Somewhere")
    assert repo.submit_order(o2["id"], 10)["status"] == "submitted"
    kind, busy = repo.create_or_get_draft(p1, 10)
    assert kind == "busy" and busy["id"] == o2["id"]


def test_closed_post_refused():
    m = make_menu()
    p = make_post(m)
    repo.close_post(p)
    assert repo.create_or_get_draft(p, 10) == ("closed", None)
    assert repo.create_or_get_draft(9999, 10) == ("closed", None)


def test_item_quantities_and_total():
    m = make_menu()
    p = make_post(m)
    _, o = repo.create_or_get_draft(p, 10)
    a, b = [r["item_id"] for r in repo.picker_rows(o["id"])]
    assert repo.bump_item_qty(o["id"], a, 2) == 2
    assert repo.bump_item_qty(o["id"], b, 1) == 1
    assert repo.bump_item_qty(o["id"], a, -5) == 0       # cannot go below zero
    assert repo.bump_item_qty(o["id"], b, 50) == repo.MAX_QTY
    assert repo.order_total(o["id"]) == repo.MAX_QTY * 1250
    assert repo.bump_item_qty(o["id"], 999, 1) is None   # unknown item


def test_submit_requires_items_location_stage():
    m = make_menu()
    p = make_post(m)
    _, o = repo.create_or_get_draft(p, 10)
    assert repo.submit_order(o["id"], 10) is None         # wrong stage
    repo.set_draft_stage(o["id"], "items", "location")
    assert not repo.save_location(o["id"], None, None, "x") is False
    assert repo.submit_order(o["id"], 10) is None         # no items, total 0
    assert repo.submit_order(o["id"], 11) is None         # not the owner


def _submitted(customer=10, driver=500, backup=None):
    m = make_menu(driver=driver, backup=backup)
    p = make_post(m)
    _, o = repo.create_or_get_draft(p, customer)
    a = repo.picker_rows(o["id"])[0]["item_id"]
    repo.bump_item_qty(o["id"], a, 2)
    repo.set_draft_stage(o["id"], "items", "location")
    repo.save_location(o["id"], 52.5, 13.4, "Door 3")
    return repo.submit_order(o["id"], customer)


def test_transition_compare_and_set():
    o = _submitted()
    oid = o["id"]
    assert o["total_cents"] == 5000
    exp = utils.to_s(utils.now_utc())
    assert repo.offer_order(oid, 500, "primary", exp)["status"] == "offered"
    # wrong driver cannot accept
    assert repo.transition(oid, "accepted", "driver:501", expected_from="offered", expected_driver=501) is None
    assert repo.transition(oid, "accepted", "driver:500", expected_from="offered", expected_driver=500)["status"] == "accepted"
    # duplicate tap does nothing
    assert repo.transition(oid, "accepted", "driver:500", expected_from="offered", expected_driver=500) is None
    # invalid jump is rejected
    assert repo.transition(oid, "delivered", "driver:500") is None
    events = [(e[0], e[1]) for e in _events(oid)]
    assert ("draft", "submitted") in events and ("offered", "accepted") in events


def _events(oid):
    with repo.tx(write=False) as c:
        rows = c.execute("SELECT from_status, to_status FROM order_events WHERE order_id=? ORDER BY id", (oid,)).fetchall()
    return [(r["from_status"], r["to_status"]) for r in rows]


def test_disallowed_field_rejected():
    o = _submitted()
    try:
        repo.set_order_fields(o["id"], status="delivered")
        assert False, "should raise"
    except ValueError:
        pass


def test_terminal_orders_are_frozen_and_free_the_customer():
    o = _submitted()
    assert repo.transition(o["id"], "cancelled", "customer:10")["closed_at"]
    assert repo.transition(o["id"], "accepted", "x") is None
    assert repo.open_order_for_customer(10) is None


def test_relay_lookup_and_focus():
    o = _submitted()
    oid = o["id"]
    repo.offer_order(oid, 500, "primary", utils.now_s())
    repo.transition(oid, "accepted", "driver:500", expected_from="offered", expected_driver=500)
    assert repo.relay_order_for_customer(10)["id"] == oid
    assert [r["id"] for r in repo.relay_orders_for_driver(500)] == [oid]
    assert repo.driver_target_order(500)["id"] == oid
    assert repo.driver_target_order(501) is None


def test_scrub_removes_personal_data():
    o = _submitted()
    oid = o["id"]
    repo.set_order_fields(oid, spot_photo_file_id="FILE", spot_msg_id=5, loc_msg_id=6)
    repo.transition(oid, "cancelled", "admin")
    far_future = utils.to_s(utils.now_utc().replace(year=2099))
    due = repo.orders_to_scrub(far_future)
    assert [r["id"] for r in due] == [oid]
    repo.scrub_order(oid)
    row = repo.get_order(oid)
    assert row["location_lat"] is None and row["location_note"] is None
    assert row["spot_photo_file_id"] is None and row["loc_msg_id"] is None
    assert row["total_cents"] == 5000 and row["status"] == "cancelled" and row["cleaned_at"]
    assert repo.orders_to_scrub(far_future) == []


def test_recent_cancels_ignore_drafts():
    m = make_menu()
    p = make_post(m)
    _, o = repo.create_or_get_draft(p, 10)
    repo.transition(o["id"], "cancelled", "customer:10")   # draft cancel: not counted
    assert repo.recent_customer_cancels(10, "2000-01-01 00:00:00") == 0
    o2 = _submitted()
    repo.transition(o2["id"], "cancelled", "customer:10")
    assert repo.recent_customer_cancels(10, "2000-01-01 00:00:00") == 1


def test_members_and_bans():
    repo.upsert_member_consent(10)
    repo.touch_member_pending(11)                      # joined with no consent
    repo.set_member_status(10, "approved")
    assert repo.get_member(10)["joined_at"]
    assert repo.recover_targets() == [10]              # only consented members
    repo.ban(10, "leak")
    assert repo.is_banned(10) and repo.get_member(10)["status"] == "banned"
    assert repo.recover_targets() == []
    assert repo.unban(10) and not repo.is_banned(10)


def test_two_processes_can_write_at_once(tmp_path):
    """Both bots write to the same file; short IMMEDIATE transactions must not raise 'database is locked'."""
    errors = []

    def worker(name):
        try:
            for _ in range(40):
                repo.beat(name)
                repo.kv_set(f"k-{name}", "v")
                repo.add_media(f"{name}-{_}", "u", "c")
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert repo.queue_size() == 6 * 40
