"""telegram_check and notify against a fake Bot API (httpx.MockTransport)."""
import dataclasses
import json

import httpx

from berlin_nights import notify
from berlin_nights.telegram_check import FAIL, OK, WARN, check, find_ids

POSTER, GATE = "1:poster", "2:gate"


def fake_api(overrides=None, blocked_admins=()):
    """Bot API where everything is set up correctly unless overridden."""
    sent = []
    good = {
        (POSTER, "getMe"): {"id": 1, "username": "bn_poster_bot"},
        (GATE, "getMe"): {"id": 2, "username": "test_gate_bot"},
        (POSTER, "getChat"): {"type": "channel", "title": "BN test"},
        (POSTER, "getChatMember"): {"status": "administrator", "can_post_messages": True},
        (GATE, "getChat"): {"type": "supergroup", "title": "Market test", "has_protected_content": True,
                            "permissions": {"can_invite_users": False}},
        (GATE, "getChatMember"): {"status": "administrator", "can_invite_users": True,
                                  "can_restrict_members": True},
    }
    good.update(overrides or {})

    def handler(request: httpx.Request):
        _, token, method = request.url.path.split("/", 2)
        token = token.removeprefix("bot")
        body = json.loads(request.content or b"{}")
        if method == "sendMessage":
            if body["chat_id"] in blocked_admins:
                return httpx.Response(200, json={"ok": False, "description": "Forbidden: bot can't initiate"})
            sent.append((token, body["chat_id"], body["text"]))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        result = good.get((token, method))
        if isinstance(result, Exception) or result is None:
            return httpx.Response(200, json={"ok": False, "description": f"Bad Request: {method}"})
        return httpx.Response(200, json={"ok": True, "result": result})
    return httpx.Client(transport=httpx.MockTransport(handler)), sent


def cfg(settings, **kw):
    base = dict(poster_token=POSTER, gatekeeper_token=GATE, channel_id=-1001, privacy_url="https://x/privacy")
    return dataclasses.replace(settings, **{**base, **kw})


def levels(lines):
    return [line.level for line in lines]


def test_everything_correct_passes_and_pings_admins(settings):
    client, sent = fake_api()
    lines = check(cfg(settings), client)
    assert FAIL not in levels(lines), [l.text for l in lines]
    assert {(t, c) for t, c, _ in sent} == {(POSTER, 111), (GATE, 111)}


def test_missing_rights_and_loose_group_settings_are_reported(settings):
    client, _ = fake_api({
        (POSTER, "getChatMember"): {"status": "member"},
        (GATE, "getChatMember"): {"status": "administrator", "can_invite_users": True},
        (GATE, "getChat"): {"type": "supergroup", "title": "M", "username": "openmarket",
                            "permissions": {"can_invite_users": True}},
    })
    text = "\n".join(f"{l.level} {l.text}" for l in check(cfg(settings), client))
    assert "can post" not in text and "Post messages" in text
    assert "Ban users" in text and "PUBLIC" in text
    assert "Add users" in text and "Restrict saving content" in text


def test_same_token_wrong_username_and_unreached_admin(settings):
    client, _ = fake_api(blocked_admins=(111,))
    s = cfg(settings, gatekeeper_username="other_bot")
    s = dataclasses.replace(s, gatekeeper_token=POSTER)
    text = "\n".join(l.text for l in check(s, client))
    assert "SAME token" in text and "press Start" in text


def test_bad_token_stops_cleanly(settings):
    client, _ = fake_api({(POSTER, "getMe"): None})
    lines = check(cfg(settings), client, ping_admins=False)
    assert lines[0].level == FAIL and "token rejected" in lines[0].text
    assert POSTER not in " ".join(l.text for l in lines)   # never print a token


def test_find_ids_lists_chats_and_explains_conflict():
    updates = [{"message": {"chat": {"id": 111, "type": "private", "first_name": "Ana"}}},
               {"my_chat_member": {"chat": {"id": -1002, "type": "supergroup", "title": "Market"}}},
               {"channel_post": {"chat": {"id": -1001, "type": "channel", "title": "BN"}}}]
    client, _ = fake_api({(GATE, "getUpdates"): updates})
    rows = find_ids(client, GATE)
    assert len(rows) == 3 and any("MARKET_CHAT_ID" in r and "-1002" in r for r in rows)

    def conflict(request):
        return httpx.Response(200, json={"ok": False, "description": "Conflict: terminated by other getUpdates"})
    try:
        find_ids(httpx.Client(transport=httpx.MockTransport(conflict)), GATE)
        assert False
    except Exception as e:
        assert "Stop it first" in str(e)


def test_notify_splits_and_falls_back_to_gatekeeper(settings):
    client, sent = fake_api()
    assert len(notify.chunks("x" * 9000)) == 3
    assert notify.chunks("a\nb\n") == ["a\nb\n"]
    s = cfg(settings, poster_token="")      # poster bot unavailable
    assert notify.send(s, client, "hello")
    assert sent == [(GATE, 111, "hello")]
