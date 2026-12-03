# Berlin Nights marketplace bots (additive to the root project)

This folder adds two bots to the existing Berlin Nights project (one level up: `berlin_nights/`,
root `PROJECT_TRUTH.md`). The existing **Poster bot** and **Gatekeeper bot** are not touched,
not deleted, and not overridden by anything here — they run exactly as they do today.

Read first: the root `PROJECT_TRUTH.md` (rules and decisions — it wins over this file), then
this folder's `SPEC_MARKET_BOT.md` for these two bots' design.

## Stack

- Python 3.11+, python-telegram-bot 21 (with job-queue), SQLite (WAL mode)
- Deployment: same Ubuntu VPS, systemd for the bots

## Two new bots, two new processes, two new tokens

| Bot | Job |
|---|---|
| Menu Drop bot | Admin enters menus and drivers; posts a menu to the private group every 15 minutes; closes old posts |
| Ordering bot | Orders, driver offers, relay chat, spot photo request, cleanup |

The Menu Drop and Ordering bots share one database and never call each other, and never call
or share state with the gatekeeper bot. The Order button under each menu post is a URL deep
link to the Ordering bot. The two new bots watch each other through heartbeat rows.

**Group access stays the gatekeeper bot's job** — consent, selfie vetting, admin approval, join
requests, invite links, all unchanged. The Ordering bot only ever checks live group membership
(`get_chat_member`) before letting someone order; it has no access/consent flow of its own.

## Layout

```
marketplace-bots/
├── CLAUDE.md, PROJECT_TRUTH.md, SPEC_MARKET_BOT.md, README.md
├── requirements.txt, requirements-dev.txt, .env.example
├── src/
│   ├── config.py          # lazy env loading, require(...)
│   ├── common/            # utils.py, notify.py
│   ├── db/                # core.py (schema, tx), repo.py (all SQL)
│   ├── menu_bot/          # main.py, service.py, rules.py, handlers/admin.py, jobs/
│   └── order_bot/         # main.py, service.py, states.py, handlers/, jobs/jobs.py
├── web/index.html
├── deploy/                # 2 systemd units, setup.md, recovery.md
└── tests/                 # fake bot in conftest.py
```

Handlers are thin and call `service.py` functions that take a `bot`, so logic is tested with a fake bot.

## Commands

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                 # fill in TEST values first
python -m src.menu_bot.main          # menu drop bot
python -m src.order_bot.main         # ordering bot
pytest                               # tests
```

## Environment variables

`MENU_BOT_TOKEN`, `ORDER_BOT_TOKEN`, `ORDER_BOT_USERNAME`, `MARKET_CHAT_ID`, `ADMIN_IDS`,
`DROP_INTERVAL_MIN`, `OFFER_TIMEOUT_SEC`, `CLEANUP_AFTER_HOURS`, `DB_PATH`, `DRY_RUN`,
`ALLOW_NICOTINE_ITEMS` and more. See `.env.example`. Test and live use separate `.env` files.
The public channel's poster bot token and the gatekeeper's token stay in the root `.env`.

## Conventions

- Read all settings through `config.py`; never hardcode tokens or chat IDs.
- Never commit `.env`, `*.db`, or logs.
- All database access goes through the shared db layer. Keep transactions short (two bots write at once).
- Each table has one owning bot (see `SPEC_MARKET_BOT.md` A1 and A5). Do not write to another bot's tables.
- Handlers are async; keep blocking work out of handlers.
- Order status changes only through the state machine; invalid transitions are rejected and every change is logged to `order_events`.
- Callback data must be checked against the acting user's role and the current state.
- Log errors with `log.exception`. A failed post is marked `failed`, not retried forever.
- Never log relay message contents.

## Rules (do not break)

1. **Public surfaces stay clean:** nightlife content only. No products, prices, or
   alcohol, vape, or adult-item promotion in the channel, website, bot descriptions, or ads.
2. **Never advertise the marketplace** in ads or public posts beyond a mild teaser.
3. **Gatekeeper stays the sole access gate.** These two bots never add, replace, or shortcut
   the gatekeeper's consent/selfie/join-approval flow.
4. **ID check at handover is mandatory** for age-restricted items. A driver cannot mark an
   order delivered without confirming it. No unattended drop-offs for age-restricted items.
5. **Privacy:** customer username and phone are never shown to drivers. Exact location and
   spot photos go only to the accepted driver and admins, and are deleted after the retention window.
6. **Vape and nicotine items are blocked** until legal clearance is recorded in `PROJECT_TRUTH.md`.

## Notes for Claude Code

- Start by reading the root `PROJECT_TRUTH.md`, this folder's `SPEC_MARKET_BOT.md`, then the existing code.
- Before large changes, propose the plan, then make small commits.
- Never run against the live channel or group while testing. Use test bots and test chats.
