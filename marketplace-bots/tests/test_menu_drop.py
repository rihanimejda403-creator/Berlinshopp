from src import config
from src.db import repo
from src.menu_bot import rules, service
from tests.conftest import callbacks, run


def setup_menu(title="Menu A", driver=500, online=True, items=(("Item A", 2500),), photo=None, window=("00:00", "23:59")):
    repo.add_driver(driver, f"D{driver}")
    repo.set_driver_reachable(driver)
    if online:
        repo.set_driver_status(driver, "online")
    return repo.create_menu(title, photo, "Mitte", driver, None, window[0], window[1], list(items))


def order_bot_alive():
    repo.beat("order_bot")


def test_post_has_order_deeplink_and_notice(bot):
    order_bot_alive()
    mid = setup_menu()
    result = run(service.run_drop(bot))
    assert result.startswith("posted menu")
    sent = bot.to(config.MARKET_CHAT_ID, "send_message")[0]
    assert "Item A: 25.00 EUR" in sent["text"] and "18+" in sent["text"]
    button = sent["reply_markup"].inline_keyboard[0][0]
    post = repo.open_posts()[0]
    assert button.url == f"https://t.me/orders_test_bot?start=order_{post['id']}"
    assert post["group_message_id"] and repo.get_menu(mid)["last_posted_at"]


def test_round_robin_and_previous_post_closed(bot):
    order_bot_alive()
    a = setup_menu("A", driver=500)
    b = setup_menu("B", driver=501)
    run(service.run_drop(bot))
    first = repo.open_posts()
    assert len(first) == 1 and first[0]["menu_id"] == a
    run(service.run_drop(bot))
    open_now = repo.open_posts()
    assert len(open_now) == 1 and open_now[0]["menu_id"] == b          # next menu, previous closed
    assert repo.get_post(first[0]["id"])["closed_at"] is not None
    closed_edit = [kw for m, kw in bot.calls if m == "edit_message_text"][0]
    assert closed_edit["reply_markup"] is None and "Closed" in closed_edit["text"]
    run(service.run_drop(bot))
    assert repo.open_posts()[0]["menu_id"] == a                        # wraps around


def test_skips_paused_offline_and_outside_window(bot):
    order_bot_alive()
    paused = setup_menu("Paused", driver=500)
    repo.set_menu_status(paused, "paused")
    setup_menu("Offline", driver=501, online=False)
    setup_menu("Window", driver=502, window=("00:00", "00:01"))        # almost always outside
    ok = setup_menu("OK", driver=503)
    from src.common import utils
    import datetime as dt
    now = utils.local_now()
    if now.time() < dt.time(0, 2):                                      # extremely unlikely edge
        return
    run(service.run_drop(bot))
    assert repo.open_posts()[0]["menu_id"] == ok


def test_nothing_eligible_alerts_admin_once(bot):
    order_bot_alive()
    setup_menu(online=False)
    assert run(service.run_drop(bot)) == "nothing eligible"
    assert run(service.run_drop(bot)) == "nothing eligible"
    admin_msgs = bot.to(1, "send_message")
    assert len(admin_msgs) == 1                                         # no spam
    assert repo.open_posts() == []


def test_stale_ordering_bot_pauses_drops(bot):
    setup_menu()
    assert "paused" in run(service.run_drop(bot))                       # never seen
    assert repo.open_posts() == []
    assert len(bot.to(1, "send_message")) == 1
    order_bot_alive()
    assert run(service.run_drop(bot)).startswith("posted")
    assert any("back" in t for t in bot.texts_to(1))                    # recovery notice


def test_failed_send_keeps_previous_post_open(bot):
    order_bot_alive()
    setup_menu("A", driver=500)
    run(service.run_drop(bot))
    previous = repo.open_posts()[0]
    setup_menu("B", driver=501)
    bot.fail_send_to.add(config.MARKET_CHAT_ID)
    assert "failed" in run(service.run_drop(bot))
    still_open = repo.open_posts()
    assert [p["id"] for p in still_open] == [previous["id"]]
    assert len(bot.to(1, "send_message")) == 1                          # admin alerted


def test_photo_menu_uses_send_photo_and_caption_edit(bot):
    order_bot_alive()
    setup_menu("Photo", driver=500, photo="FILEID")
    setup_menu("Next", driver=501)
    run(service.run_drop(bot))
    assert bot.to(config.MARKET_CHAT_ID, "send_photo")[0]["photo"] == "FILEID"
    run(service.run_drop(bot))
    assert any(m == "edit_message_caption" for m, _ in bot.calls)


def test_dry_run_posts_nothing(bot, monkeypatch):
    monkeypatch.setattr(config, "DRY_RUN", True)
    order_bot_alive()
    setup_menu()
    assert run(service.run_drop(bot)).startswith("dry-run")
    assert bot.calls == [] and repo.open_posts() == []


def test_closing_survives_telegram_edit_failure(bot):
    order_bot_alive()
    setup_menu("A", driver=500)
    setup_menu("B", driver=501)
    run(service.run_drop(bot))
    first = repo.open_posts()[0]
    bot.fail_edit = True
    run(service.run_drop(bot))
    assert repo.get_post(first["id"])["closed_at"] is not None


def test_backup_driver_keeps_menu_eligible(bot):
    order_bot_alive()
    repo.add_driver(500, "Primary")
    repo.set_driver_reachable(500)                                      # offline
    repo.add_driver(501, "Backup")
    repo.set_driver_reachable(501)
    repo.set_driver_status(501, "online")
    repo.create_menu("M", None, "Mitte", 500, 501, "00:00", "23:59", [("I", 100)])
    assert run(service.run_drop(bot)).startswith("posted")


def test_rules_validation_and_blocked_words():
    assert rules.check_title("Night menu")[0] == "Night menu"
    assert rules.check_title("")[1]
    assert rules.check_title("Vape night")[1] == rules.BLOCKED_MSG
    assert rules.check_area("Mitte")[0] == "Mitte"
    items, err = rules.check_items("A - 5\nB - 6.5")
    assert items == [("A", 500), ("B", 650)] and err is None
    assert rules.check_items("A - 5\nvape pods - 9")[1] == rules.BLOCKED_MSG
    assert "could not read" in rules.check_items("nonsense")[1]
    assert rules.check_window("18:00-23:30")[0] == ("18:00", "23:30")
    assert rules.check_window("x")[1]
