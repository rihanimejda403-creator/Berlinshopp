"""End-to-end order flow against a fake Telegram bot."""

from src import config
from src.db import repo
from src.order_bot import service, states
from tests.conftest import callbacks, run

CUSTOMER = 777
DRIVER = 500
BACKUP = 501
PAST = "2000-01-01 00:00:00"


def world(bot, backup=True):
    repo.beat("order_bot")
    repo.add_driver(DRIVER, "Driver")
    repo.set_driver_reachable(DRIVER)
    repo.set_driver_status(DRIVER, "online")
    if backup:
        repo.add_driver(BACKUP, "Backup")
        repo.set_driver_reachable(BACKUP)
        repo.set_driver_status(BACKUP, "online")
    menu = repo.create_menu(
        "Night menu", None, "Mitte", DRIVER, BACKUP if backup else None, "00:00", "23:59",
        [("Item A", 2500), ("Item B", 1250)],
    )
    post = repo.create_post(menu, "body", False)
    repo.set_post_message(post, 55)
    bot.member_status[CUSTOMER] = "member"
    return menu, post


def place_order(bot, post, customer=CUSTOMER, lat=52.5, lon=13.4, note="Door 3"):
    run(service.begin_order(bot, customer, post))
    oid = repo.draft_for_customer(customer)["id"]
    item = repo.picker_rows(oid)[0]["item_id"]
    assert run(service.change_qty(bot, customer, customer, 1, oid, item, 1)) is None
    assert run(service.change_qty(bot, customer, customer, 1, oid, item, 1)) is None
    assert run(service.items_done(bot, customer, customer, 1, oid)) is None
    assert run(service.receive_location(bot, customer, lat, lon, note)) is True
    assert run(service.confirm_order(bot, customer, customer, 1, oid)) is None
    return oid


def accepted_order(bot, post, **kw):
    oid = place_order(bot, post, **kw)
    assert run(service.accept_offer(bot, DRIVER, oid)) is None
    return oid


# ------------------------------------------------------------------ happy path

def test_full_happy_path_and_privacy(bot):
    _, post = world(bot)
    run(service.begin_order(bot, CUSTOMER, post))
    picker = bot.last_markup(CUSTOMER)
    assert any(c.startswith("q:") for c in callbacks(picker)) and any(c.startswith("qd:") for c in callbacks(picker))
    oid = repo.draft_for_customer(CUSTOMER)["id"]

    item = repo.picker_rows(oid)[0]["item_id"]
    run(service.change_qty(bot, CUSTOMER, CUSTOMER, 1, oid, item, 1))
    run(service.change_qty(bot, CUSTOMER, CUSTOMER, 1, oid, item, 1))
    run(service.items_done(bot, CUSTOMER, CUSTOMER, 1, oid))
    assert any("location" in t.lower() for t in bot.texts_to(CUSTOMER))
    assert run(service.receive_location(bot, CUSTOMER, 52.5, 13.4, "Door 3, second floor"))
    assert any(c.startswith("cf:") for c in callbacks(bot.last_markup(CUSTOMER)))
    run(service.confirm_order(bot, CUSTOMER, CUSTOMER, 1, oid))

    order = repo.get_order(oid)
    assert order["status"] == states.OFFERED and order["driver_id"] == DRIVER and order["total_cents"] == 5000

    # The offer shows only the approximate area, never the exact location or the address note.
    offer = bot.to(DRIVER, "send_message")[0]
    assert "Area: Mitte" in offer["text"] and "50.00 EUR" in offer["text"]
    assert "Door 3" not in offer["text"] and "52.5" not in offer["text"]
    assert not bot.to(DRIVER, "send_location")
    assert sorted(callbacks(offer["reply_markup"])) == sorted([f"ac:{oid}", f"dc:{oid}"])

    # Accept: exact location, card with the note, customer informed, spot photo requested automatically.
    assert run(service.accept_offer(bot, DRIVER, oid)) is None
    order = repo.get_order(oid)
    assert order["status"] == states.SPOT_PHOTO_REQUESTED
    pin = bot.to(DRIVER, "send_location")[0]
    assert (pin["latitude"], pin["longitude"]) == (52.5, 13.4)
    card = [kw for m, kw in bot.calls if m == "send_message" and kw["chat_id"] == DRIVER][-1]
    assert "Door 3, second floor" in card["text"] and "photo ID" in card["text"]
    assert f"st:{oid}:ow" in callbacks(card["reply_markup"])
    customer_texts = bot.texts_to(CUSTOMER)
    assert any("accepted" in t for t in customer_texts)
    assert any("photo of the handover spot" in t for t in customer_texts)

    # Customer sends the spot photo: forwarded to the driver with the ID reminder.
    assert run(service.relay_photo(bot, CUSTOMER, "PHOTO1")) is True
    sent = bot.to(DRIVER, "send_photo")[0]
    assert sent["photo"] == "PHOTO1" and "Check the buyer's photo ID" in sent["caption"]
    order = repo.get_order(oid)
    assert order["status"] == states.PHOTO_RECEIVED and order["spot_photo_file_id"] == "PHOTO1" and order["spot_msg_id"]
    assert "spot photo received" in [kw for m, kw in bot.calls if m == "edit_message_text" and kw["chat_id"] == DRIVER][-1]["text"]

    # Relay text both ways, with role labels and no identities.
    assert run(service.relay_text(bot, CUSTOMER, "I am at the blue door"))
    assert any(t == f"Customer (order #{oid}): I am at the blue door" for t in bot.texts_to(DRIVER))
    assert run(service.relay_text(bot, DRIVER, "Two minutes"))
    assert any(t == f"Driver (order #{oid}): Two minutes" for t in bot.texts_to(CUSTOMER))

    # The ID check cannot be skipped: no delivery before arrival.
    assert run(service.driver_action(bot, DRIVER, oid, "dl")) == "Press Arrived first."
    assert run(service.driver_action(bot, DRIVER, oid, "ow")) is None
    assert run(service.driver_action(bot, DRIVER, oid, "dl")) == "Press Arrived first."
    assert run(service.confirm_delivered(bot, DRIVER, oid)) is not None
    assert repo.get_order(oid)["status"] == states.ON_THE_WAY
    assert run(service.driver_action(bot, DRIVER, oid, "ar")) is None
    assert any("Have your photo ID ready" in t for t in bot.texts_to(CUSTOMER))
    assert run(service.driver_action(bot, DRIVER, oid, "dl")) is None
    prompt = bot.last_markup(DRIVER)
    assert f"idok:{oid}" in callbacks(prompt)
    assert repo.get_order(oid)["status"] == states.ARRIVED     # asking is not delivering
    assert run(service.confirm_delivered(bot, DRIVER, oid)) is None
    assert repo.get_order(oid)["status"] == states.DELIVERED
    assert run(service.confirm_delivered(bot, DRIVER, oid)) is not None   # duplicate tap
    assert any("delivered" in t for t in bot.texts_to(CUSTOMER))

    # The driver never received anything that identifies the customer.
    for t in bot.texts_to(DRIVER):
        assert str(CUSTOMER) not in t and "@" not in t
    # The customer is free to order again.
    assert repo.open_order_for_customer(CUSTOMER) is None
    reasons = [(e[0], e[1]) for e in _events(oid)]
    assert reasons[0] == (None, "draft") and reasons[-1] == ("arrived", "delivered")


def _events(oid):
    with repo.tx(write=False) as c:
        rows = c.execute("SELECT from_status, to_status FROM order_events WHERE order_id=? ORDER BY id", (oid,)).fetchall()
    return [(r["from_status"], r["to_status"]) for r in rows]


def test_text_only_address_sends_no_pin(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post, lat=None, lon=None, note="Corner of the park, blue bench")
    assert not bot.to(DRIVER, "send_location")
    card = [kw for m, kw in bot.calls if m == "send_message" and kw["chat_id"] == DRIVER][-1]
    assert "blue bench" in card["text"]
    assert repo.get_order(oid)["loc_msg_id"] is None


def test_empty_location_step_asks_again(bot):
    _, post = world(bot)
    run(service.begin_order(bot, CUSTOMER, post))
    oid = repo.draft_for_customer(CUSTOMER)["id"]
    run(service.change_qty(bot, CUSTOMER, CUSTOMER, 1, oid, repo.picker_rows(oid)[0]["item_id"], 1))
    run(service.items_done(bot, CUSTOMER, CUSTOMER, 1, oid))
    assert run(service.receive_location(bot, CUSTOMER, None, None, "   "))
    assert repo.get_order(oid)["draft_stage"] == "location"
    assert "Please send a location" in bot.texts_to(CUSTOMER)[-1]


def test_done_needs_items(bot):
    _, post = world(bot)
    run(service.begin_order(bot, CUSTOMER, post))
    oid = repo.draft_for_customer(CUSTOMER)["id"]
    assert run(service.items_done(bot, CUSTOMER, CUSTOMER, 1, oid)) == "Pick at least one item first."


def test_other_users_cannot_touch_my_order(bot):
    _, post = world(bot)
    run(service.begin_order(bot, CUSTOMER, post))
    oid = repo.draft_for_customer(CUSTOMER)["id"]
    item = repo.picker_rows(oid)[0]["item_id"]
    assert run(service.change_qty(bot, 999, 999, 1, oid, item, 1)) == "This order can no longer be edited."
    assert run(service.cancel_by_customer(bot, 999, oid)) == "Order not found."


# ------------------------------------------------------------------ who may order

def test_refusals(bot):
    _, post = world(bot)
    run(service.begin_order(bot, 31, post))                       # not a group member
    assert "Only group members" in bot.texts_to(31)[-1]
    bot.member_status[32] = "member"
    repo.ban(32)
    run(service.begin_order(bot, 32, post))
    assert "not available" in bot.texts_to(32)[-1]
    bot.member_status[33] = "left"
    run(service.begin_order(bot, 33, post))
    assert "Only group members" in bot.texts_to(33)[-1]
    repo.close_post(post)
    run(service.begin_order(bot, CUSTOMER, post))
    assert "closed" in bot.texts_to(CUSTOMER)[-1]
    assert repo.draft_for_customer(CUSTOMER) is None


def test_no_driver_online_refused(bot):
    _, post = world(bot, backup=False)
    repo.set_driver_status(DRIVER, "offline")
    run(service.begin_order(bot, CUSTOMER, post))
    assert "No driver is online" in bot.texts_to(CUSTOMER)[-1]


def test_one_open_order_at_a_time(bot):
    _, post = world(bot)
    oid = place_order(bot, post)
    run(service.begin_order(bot, CUSTOMER, post))
    assert f"#{oid}" in bot.texts_to(CUSTOMER)[-1] and "/cancel" in bot.texts_to(CUSTOMER)[-1]


def test_too_many_cancellations_blocks(bot, monkeypatch):
    _, post = world(bot)
    monkeypatch.setattr(config, "MAX_CANCELS_PER_HOUR", 2)
    for _ in range(2):
        oid = place_order(bot, post)
        assert run(service.cancel_by_customer(bot, CUSTOMER, oid)) is None
    run(service.begin_order(bot, CUSTOMER, post))
    assert "Too many cancelled" in bot.texts_to(CUSTOMER)[-1]


# ------------------------------------------------------------------ offers

def test_wrong_driver_and_duplicate_accept(bot):
    _, post = world(bot)
    oid = place_order(bot, post)
    assert run(service.accept_offer(bot, BACKUP, oid)) == "This offer is no longer available."
    assert repo.get_order(oid)["status"] == states.OFFERED
    assert run(service.accept_offer(bot, DRIVER, oid)) is None
    assert run(service.accept_offer(bot, DRIVER, oid)) == "This offer is no longer available."
    assert len(bot.to(DRIVER, "send_location")) == 1             # not duplicated


def test_timeout_goes_to_backup_then_expires(bot):
    _, post = world(bot)
    oid = place_order(bot, post)
    repo.set_order_fields(oid, offer_expires_at=PAST)
    run(service.process_offer_timeouts(bot))
    order = repo.get_order(oid)
    assert order["status"] == states.OFFERED and order["driver_id"] == BACKUP and order["offered_to"] == "backup"
    assert any("expired" in t for t in bot.texts_to(DRIVER))     # first offer closed
    assert bot.to(BACKUP, "send_message")                         # backup got the offer
    # the backup does not answer either
    repo.set_order_fields(oid, offer_expires_at=PAST)
    run(service.process_offer_timeouts(bot))
    assert repo.get_order(oid)["status"] == states.EXPIRED
    assert "expired" in bot.texts_to(CUSTOMER)[-1]
    assert repo.open_order_for_customer(CUSTOMER) is None


def test_timeout_without_backup_expires(bot):
    _, post = world(bot, backup=False)
    oid = place_order(bot, post)
    repo.set_order_fields(oid, offer_expires_at=PAST)
    run(service.process_offer_timeouts(bot))
    assert repo.get_order(oid)["status"] == states.EXPIRED


def test_not_yet_expired_offer_is_left_alone(bot):
    _, post = world(bot)
    oid = place_order(bot, post)
    run(service.process_offer_timeouts(bot))
    assert repo.get_order(oid)["driver_id"] == DRIVER and repo.get_order(oid)["offered_to"] == "primary"


def test_decline_goes_to_backup_then_all_declined(bot):
    _, post = world(bot)
    oid = place_order(bot, post)
    assert run(service.decline_offer(bot, BACKUP, oid)) == "This offer is no longer available."
    assert run(service.decline_offer(bot, DRIVER, oid)) is None
    assert repo.get_order(oid)["driver_id"] == BACKUP
    assert run(service.decline_offer(bot, BACKUP, oid)) is None
    assert repo.get_order(oid)["status"] == states.EXPIRED
    assert "No driver could take" in bot.texts_to(CUSTOMER)[-1]


def test_blocked_driver_falls_through_to_backup(bot):
    _, post = world(bot)
    bot.fail_send_to.add(DRIVER)                                  # primary blocked the bot
    oid = place_order(bot, post)
    order = repo.get_order(oid)
    assert order["status"] == states.OFFERED and order["driver_id"] == BACKUP


def test_everyone_unreachable_fails_and_alerts_admin(bot):
    _, post = world(bot, backup=False)
    bot.fail_send_to.add(DRIVER)
    oid = place_order(bot, post)
    assert repo.get_order(oid)["status"] == states.FAILED
    assert "No driver is available" in bot.texts_to(CUSTOMER)[-1]
    assert any("could not be dispatched" in t for t in bot.texts_to(1))


def test_driver_going_offline_before_confirm_is_refused(bot):
    _, post = world(bot, backup=False)
    run(service.begin_order(bot, CUSTOMER, post))
    oid = repo.draft_for_customer(CUSTOMER)["id"]
    run(service.change_qty(bot, CUSTOMER, CUSTOMER, 1, oid, repo.picker_rows(oid)[0]["item_id"], 1))
    run(service.items_done(bot, CUSTOMER, CUSTOMER, 1, oid))
    run(service.receive_location(bot, CUSTOMER, None, None, "Somewhere"))
    repo.set_driver_status(DRIVER, "offline")
    assert "No driver is online" in run(service.confirm_order(bot, CUSTOMER, CUSTOMER, 1, oid))
    assert repo.get_order(oid)["status"] == states.DRAFT           # draft kept


# ------------------------------------------------------------------ cancellation

def test_customer_cancel_while_offered_closes_driver_offer(bot):
    _, post = world(bot)
    oid = place_order(bot, post)
    run(service.cancel_prompt(bot, CUSTOMER))
    assert f"ccy:{oid}" in callbacks(bot.last_markup(CUSTOMER))
    assert run(service.cancel_by_customer(bot, CUSTOMER, oid)) is None
    assert repo.get_order(oid)["status"] == states.CANCELLED
    assert any("cancelled" in kw.get("text", "") for m, kw in bot.calls
               if m == "edit_message_text" and kw["chat_id"] == DRIVER)
    assert run(service.accept_offer(bot, DRIVER, oid)) == "This offer is no longer available."


def test_customer_cancel_after_accept_tells_driver(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    assert run(service.cancel_by_customer(bot, CUSTOMER, oid)) is None
    assert any("cancelled" in t for t in bot.texts_to(DRIVER))
    # the relay is closed afterwards
    assert run(service.relay_text(bot, CUSTOMER, "hello?")) is False
    assert run(service.relay_text(bot, DRIVER, "hello?")) is False


def test_customer_cannot_cancel_after_arrival(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    run(service.driver_action(bot, DRIVER, oid, "ow"))
    run(service.driver_action(bot, DRIVER, oid, "ar"))
    assert "can no longer be cancelled" in run(service.cancel_by_customer(bot, CUSTOMER, oid))
    run(service.cancel_prompt(bot, CUSTOMER))
    assert "can no longer be cancelled" in bot.texts_to(CUSTOMER)[-1]


def test_driver_cancel_for_failed_id_check(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    assert run(service.driver_cancel(bot, BACKUP, oid, "id")) == "This order cannot be cancelled now."   # not theirs
    assert run(service.driver_cancel(bot, DRIVER, oid, "zz")) == "Unknown reason."
    assert run(service.driver_cancel(bot, DRIVER, oid, "id")) is None
    assert repo.get_order(oid)["status"] == states.CANCELLED
    assert any("photo ID check could not be completed" in t for t in bot.texts_to(CUSTOMER))
    assert any("No valid ID" in t for t in bot.texts_to(1))      # admin notified


def test_admin_cancel(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    assert run(service.admin_cancel_order(bot, oid)) == f"Order #{oid} cancelled."
    assert run(service.admin_cancel_order(bot, oid)) == "Order is already closed."
    assert run(service.admin_cancel_order(bot, 9999)) == "Order not found."
    assert any("admin" in t for t in bot.texts_to(CUSTOMER))


# ------------------------------------------------------------------ relay details

def test_relay_without_order_returns_false(bot):
    world(bot)
    assert run(service.relay_text(bot, CUSTOMER, "hi")) is False
    assert run(service.relay_photo(bot, CUSTOMER, "F")) is False
    assert run(service.relay_location(bot, CUSTOMER, 1.0, 2.0)) is False


def test_relay_location_customer_only(bot):
    _, post = world(bot)
    accepted_order(bot, post)
    assert run(service.relay_location(bot, CUSTOMER, 52.51, 13.41)) is True
    assert bot.to(DRIVER, "send_location")[-1]["latitude"] == 52.51
    assert run(service.relay_location(bot, DRIVER, 1.0, 2.0)) is False
    assert not bot.to(CUSTOMER, "send_location")


def test_second_photo_is_relayed_not_a_new_spot_photo(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    run(service.relay_photo(bot, CUSTOMER, "SPOT"))
    run(service.relay_photo(bot, CUSTOMER, "OTHER"))
    assert repo.get_order(oid)["spot_photo_file_id"] == "SPOT"
    assert bot.to(DRIVER, "send_photo")[-1]["caption"] == f"Customer (order #{oid})"


def test_driver_can_go_before_the_photo_arrives(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    assert run(service.driver_action(bot, DRIVER, oid, "ow")) is None
    assert repo.get_order(oid)["status"] == states.ON_THE_WAY
    run(service.relay_photo(bot, CUSTOMER, "LATE"))               # still reaches the driver
    assert bot.to(DRIVER, "send_photo")


def test_driver_with_two_orders_uses_focus(bot):
    _, post = world(bot)
    bot.member_status[778] = "member"
    first = accepted_order(bot, post)
    second = place_order(bot, post, customer=778)
    assert run(service.accept_offer(bot, DRIVER, second)) is None
    assert repo.driver_target_order(DRIVER)["id"] == second       # newest accepted
    repo.set_focus(DRIVER, first)
    run(service.relay_text(bot, DRIVER, "to the first"))
    assert any("to the first" in t for t in bot.texts_to(CUSTOMER))
    assert not any("to the first" in t for t in bot.texts_to(778))


def test_status_actions_by_wrong_driver(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    assert run(service.driver_action(bot, BACKUP, oid, "ow")) == "This is not your order."
    assert run(service.confirm_delivered(bot, BACKUP, oid)) is not None
    assert repo.get_order(oid)["status"] == states.SPOT_PHOTO_REQUESTED


# ------------------------------------------------------------------ cleanup and retention

def _age(oid, column, value=PAST):
    with repo.tx() as c:
        c.execute(f"UPDATE orders SET {column}=? WHERE id=?", (value, oid))


def test_cleanup_scrubs_personal_data_and_driver_chat_messages(bot):
    _, post = world(bot)
    oid = accepted_order(bot, post)
    run(service.relay_photo(bot, CUSTOMER, "SPOT"))
    for step in ("ow", "ar"):
        run(service.driver_action(bot, DRIVER, oid, step))
    run(service.confirm_delivered(bot, DRIVER, oid))
    before = repo.get_order(oid)
    assert before["location_lat"] is not None and before["spot_photo_file_id"] == "SPOT"

    assert run(service.run_cleanup(bot))["scrubbed"] == 0        # too recent
    _age(oid, "closed_at")
    assert run(service.run_cleanup(bot))["scrubbed"] == 1
    after = repo.get_order(oid)
    assert after["location_lat"] is None and after["location_note"] is None
    assert after["spot_photo_file_id"] is None and after["cleaned_at"]
    assert after["total_cents"] == 5000 and after["status"] == states.DELIVERED
    deleted = {kw["message_id"] for m, kw in bot.calls if m == "delete_message" and kw["chat_id"] == DRIVER}
    assert {before["spot_msg_id"], before["loc_msg_id"], before["note_msg_id"]} <= deleted
    assert run(service.run_cleanup(bot))["scrubbed"] == 0        # only once


def test_cleanup_cancels_stale_drafts_and_fails_stuck_orders(bot):
    _, post = world(bot)
    run(service.begin_order(bot, CUSTOMER, post))
    draft = repo.draft_for_customer(CUSTOMER)["id"]
    _age(draft, "created_at")
    assert run(service.run_cleanup(bot))["drafts"] == 1
    assert repo.get_order(draft)["status"] == states.CANCELLED

    oid = accepted_order(bot, post)
    _age(oid, "updated_at")
    assert run(service.run_cleanup(bot))["stale"] == 1
    assert repo.get_order(oid)["status"] == states.FAILED
    assert any("inactive" in t for t in bot.texts_to(CUSTOMER)) and any("inactive" in t for t in bot.texts_to(DRIVER))
    assert repo.open_order_for_customer(CUSTOMER) is None
