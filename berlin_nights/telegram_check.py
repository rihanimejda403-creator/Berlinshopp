"""Connect and verify the Telegram side (run on the server or the laptop).

    python -m berlin_nights.telegram_check check            # verify everything in the env file
    python -m berlin_nights.telegram_check ids poster       # list chats/users the bot has seen
    python -m berlin_nights.telegram_check ids gatekeeper

`check` verifies: both tokens work and differ, the gatekeeper username matches,
the poster bot can post in the channel, the gatekeeper bot has invite + ban
rights in a private supergroup, members can't add people, saving is restricted,
and every admin pressed /start on both bots (each admin gets a short test message).

`ids` needs the bot STOPPED (Telegram allows one reader at a time). Add the bot to
the chat or send it /start first, then run it. Tokens are never printed.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

import httpx

from .alerts import quiet_http_logs
from .config import Settings, load_settings

API = "https://api.telegram.org/bot{token}/{method}"
OK, WARN, FAIL = "✅", "⚠️", "❌"


class ApiError(RuntimeError):
    pass


@dataclass
class Line:
    level: str
    text: str


def call(client: httpx.Client, token: str, method: str, **params):
    try:
        r = client.post(API.format(token=token, method=method), json=params, timeout=20)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise ApiError(f"{method}: network error ({type(e).__name__})") from None
    if not data.get("ok"):
        raise ApiError(f"{method}: {data.get('description', 'unknown error')}")
    return data["result"]


def _bot(client, token: str, label: str, out: list[Line]) -> dict | None:
    if not token:
        out.append(Line(FAIL, f"{label}: token missing in the env file"))
        return None
    try:
        me = call(client, token, "getMe")
    except ApiError as e:
        out.append(Line(FAIL, f"{label}: token rejected ({e}). Copy it again from @BotFather"))
        return None
    out.append(Line(OK, f"{label}: @{me['username']}"))
    return me


def check(settings: Settings, client: httpx.Client, *, ping_admins: bool = True) -> list[Line]:
    s, out = settings, []
    poster = _bot(client, s.poster_token, "Poster bot", out)
    gate = _bot(client, s.gatekeeper_token, "Gatekeeper bot", out)
    if s.poster_token and s.poster_token == s.gatekeeper_token:
        out.append(Line(FAIL, "Both bots use the SAME token. Create two bots (section 3 rule: bot separation)"))
    if gate and s.gatekeeper_username and gate["username"].lower() != s.gatekeeper_username.lower():
        out.append(Line(FAIL, f"GATEKEEPER_BOT_USERNAME is '{s.gatekeeper_username}' but the token "
                              f"belongs to @{gate['username']}"))
    elif gate and not s.gatekeeper_username:
        out.append(Line(WARN, f"GATEKEEPER_BOT_USERNAME empty: set it to {gate['username']} (teaser button)"))

    # channel
    if poster and s.channel_id:
        try:
            chat = call(client, s.poster_token, "getChat", chat_id=s.channel_id)
            m = call(client, s.poster_token, "getChatMember", chat_id=s.channel_id, user_id=poster["id"])
            if chat.get("type") != "channel":
                out.append(Line(FAIL, f"CHANNEL_ID points to a {chat.get('type')}, not a channel"))
            elif m.get("status") != "administrator" or not m.get("can_post_messages"):
                out.append(Line(FAIL, f"Poster bot is not an admin with 'Post messages' in '{chat.get('title')}'"))
            else:
                out.append(Line(OK, f"Channel '{chat.get('title')}': poster bot can post"))
        except ApiError as e:
            out.append(Line(FAIL, f"Channel: {e}. Is the poster bot added as admin, and CHANNEL_ID right?"))
    elif not s.channel_id:
        out.append(Line(WARN if s.dry_run else FAIL, "CHANNEL_ID empty" + (" (fine while DRY_RUN=true)" if s.dry_run else "")))

    # marketplace group
    if gate and s.market_chat_id:
        try:
            chat = call(client, s.gatekeeper_token, "getChat", chat_id=s.market_chat_id)
            m = call(client, s.gatekeeper_token, "getChatMember", chat_id=s.market_chat_id, user_id=gate["id"])
            title = chat.get("title")
            if chat.get("type") != "supergroup":
                out.append(Line(FAIL, f"MARKET_CHAT_ID is a {chat.get('type')}; it must be a supergroup (-100...)"))
            if m.get("status") != "administrator":
                out.append(Line(FAIL, f"Gatekeeper bot is not an admin in '{title}'"))
            else:
                missing = [n for k, n in (("can_invite_users", "Invite users"), ("can_restrict_members", "Ban users"))
                           if not m.get(k)]
                out.append(Line(FAIL, f"Gatekeeper bot lacks: {', '.join(missing)}") if missing
                           else Line(OK, f"Group '{title}': gatekeeper can invite and ban"))
            if chat.get("username"):
                out.append(Line(FAIL, f"Group '{title}' is PUBLIC (@{chat['username']}). Make it private"))
            if (chat.get("permissions") or {}).get("can_invite_users"):
                out.append(Line(WARN, "Members can add users: turn off Permissions → Add users (rule 3)"))
            if not chat.get("has_protected_content"):
                out.append(Line(WARN, "Restrict saving content is off: turn it on (rule 10)"))
        except ApiError as e:
            out.append(Line(FAIL, f"Group: {e}. Is the gatekeeper bot in the group, and MARKET_CHAT_ID right?"))
    elif not s.market_chat_id:
        out.append(Line(FAIL, "MARKET_CHAT_ID empty"))

    if s.admin_chat_id and gate:
        try:
            call(client, s.gatekeeper_token, "getChat", chat_id=s.admin_chat_id)
            out.append(Line(OK, "Admin review chat reachable"))
        except ApiError as e:
            out.append(Line(FAIL, f"ADMIN_CHAT_ID: {e}"))

    # admins pressed /start?
    if not s.admin_ids:
        out.append(Line(FAIL, "ADMIN_IDS empty"))
    elif ping_admins:
        for admin in sorted(s.admin_ids):
            for bot, token in ((poster, s.poster_token), (gate, s.gatekeeper_token)):
                if not bot:
                    continue
                try:
                    call(client, token, "sendMessage", chat_id=admin,
                         text="✅ Setup check: this bot can reach you.", disable_notification=True)
                    out.append(Line(OK, f"Admin {admin} reachable by @{bot['username']}"))
                except ApiError:
                    out.append(Line(FAIL, f"Admin {admin} can't be reached by @{bot['username']}: "
                                          f"open t.me/{bot['username']} and press Start"))

    out.append(Line(WARN if s.dry_run else OK,
                    "DRY_RUN=true: channel posts go to admins" if s.dry_run else "DRY_RUN=false: LIVE posting"))
    if not s.privacy_url:
        out.append(Line(WARN, "PRIVACY_URL empty: set https://<domain>/privacy before launch (rule 9)"))
    return out


def find_ids(client: httpx.Client, token: str) -> list[str]:
    """Chats and users this bot has seen recently. The bot must not be running."""
    try:
        updates = call(client, token, "getUpdates", timeout=0,
                       allowed_updates=["message", "channel_post", "my_chat_member", "chat_member"])
    except ApiError as e:
        if "Conflict" in str(e):
            raise ApiError("The bot is running. Stop it first: "
                           "sudo systemctl stop berlin-nights-poster berlin-nights-gatekeeper") from None
        raise
    seen: dict[int, str] = {}
    for u in updates:
        for key in ("message", "channel_post", "my_chat_member", "chat_member"):
            obj = u.get(key)
            if not obj:
                continue
            chat = obj.get("chat") or {}
            if chat.get("id") is not None:
                kind = chat.get("type")
                name = chat.get("title") or chat.get("first_name") or ""
                label = {"private": "user (put in ADMIN_IDS if this is an admin)",
                         "channel": "channel (CHANNEL_ID)",
                         "supergroup": "group (MARKET_CHAT_ID or ADMIN_CHAT_ID)",
                         "group": "basic group: upgrade it to a supergroup first"}.get(kind, kind)
                seen[chat["id"]] = f"{chat['id']:>16}  {label}  {name}"
    return list(seen.values())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check the Telegram setup or list chat IDs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--no-ping", action="store_true", help="don't send test messages to admins")
    i = sub.add_parser("ids")
    i.add_argument("bot", choices=["poster", "gatekeeper"])
    args = ap.parse_args(argv)
    quiet_http_logs()
    settings = load_settings()
    with httpx.Client() as client:
        if args.cmd == "check":
            lines = check(settings, client, ping_admins=not args.no_ping)
            for line in lines:
                print(f"{line.level} {line.text}")
            failed = sum(line.level == FAIL for line in lines)
            print(f"\n{'All required checks passed.' if not failed else f'{failed} problem(s) to fix.'}")
            return 1 if failed else 0
        token = settings.poster_token if args.bot == "poster" else settings.gatekeeper_token
        if not token:
            print(f"{FAIL} {args.bot} token missing in the env file")
            return 1
        try:
            rows = find_ids(client, token)
        except ApiError as e:
            print(f"{FAIL} {e}")
            return 1
        print("\n".join(rows) if rows else
              "Nothing seen yet. Send the bot /start, add it to the group, or post in the channel, then run again.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
