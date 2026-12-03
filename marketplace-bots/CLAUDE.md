# Berlin Nights Bots

Telegram project: a public nightlife channel posted automatically, and a private delivery
marketplace group run by two separate bots (menu drops every 15 minutes, and ordering with drivers).
A landing page sends visitors to the channel.

Read first: `PROJECT_TRUTH.md` (rules and decisions), then `SPEC_MARKET_BOT.md` for the marketplace bots.
If anything here conflicts with `PROJECT_TRUTH.md`, that file wins.

## Stack

- Python 3.11+, python-telegram-bot 21 (with job-queue), SQLite (WAL mode)
- httpx + BeautifulSoup for scraping (Playwright only if a source needs JS)
- Plain HTML/CSS landing page
- Deployment: Ubuntu VPS, systemd for the bots, cron for the scraper
- Code in a private GitHub repo

## Three bots, three processes, three tokens

| Bot | Job |
|---|---|
| Poster bot | Posts scraped nightlife media to the public channel |
| Menu Drop bot | Admin enters menus and drivers; posts a menu to the private group every 15 minutes; closes old posts |
| Ordering bot | Group access (consent and join approval), orders, driver offers, relay chat, spot photo request, cleanup |

The Menu Drop and Ordering bots share one database and never call each other. The Order
button under each menu post is a URL deep link to the Ordering bot. They watch each other
through heartbeat rows. The old gatekeeper bot and the selfie flow are removed. Delete leftover code.

## Layout

```
berlin-nights/
├── CLAUDE.md, PROJECT_TRUTH.md, SPEC_MARKET_BOT.md, README.md
├── requirements.txt, requirements-dev.txt, .env.example, scraper.py
├── src/
│   ├── config.py          # lazy env loading, require(...)
│   ├── common/            # utils.py, notify.py
│   ├── db/                # core.py (schema, tx), repo.py (all SQL)
│   ├── poster_bot/main.py
│   ├── menu_bot/          # main.py, service.py, rules.py, handlers/admin.py, jobs/
│   └── order_bot/         # main.py, service.py, states.py, handlers/, jobs/jobs.py
├── web/index.html
├── deploy/                # 3 systemd units, scraper.cron, backup.sh, setup.md, recovery.md
└── tests/                 # 86 tests, fake bot in conftest.py
```

Handlers are thin and call `service.py` functions that take a `bot`, so logic is tested with a fake bot.

## Commands

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                 # fill in TEST values first
python -m src.poster_bot.main        # poster bot
python -m src.menu_bot.main          # menu drop bot
python -m src.order_bot.main         # ordering bot
python scraper.py                    # run the scraper once
pytest                               # tests
```

## Environment variables

`POSTER_BOT_TOKEN`, `MENU_BOT_TOKEN`, `ORDER_BOT_TOKEN`, `ORDER_BOT_USERNAME`, `CHANNEL_ID`,
`MARKET_CHAT_ID`, `ADMIN_IDS`, `DROP_INTERVAL_MIN`, `OFFER_TIMEOUT_SEC`, `CLEANUP_AFTER_HOURS`,
`DB_PATH`, `DRY_RUN`, `ALLOW_NICOTINE_ITEMS` and more. See `.env.example`. Test and live use separate `.env` files.

## Conventions

- Read all settings through `config.py`; never hardcode tokens or chat IDs.
- Never commit `.env`, `*.db`, or logs.
- All database access goes through the shared db layer. Keep transactions short (two bots write at once).
- Each table has one owning bot (see `SPEC_MARKET_BOT.md` A1 and A5). Do not write to another bot's tables.
- Handlers are async; keep scraping and blocking work out of handlers.
- Order status changes only through the state machine; invalid transitions are rejected and every change is logged to `order_events`.
- Callback data must be checked against the acting user's role and the current state.
- Log errors with `log.exception`. A failed post is marked `failed`, not retried forever.
- Deduplicate scraped items by `source_url`.
- Never log relay message contents.

## Rules (do not break)

1. **Public surfaces stay clean:** nightlife content only. No products, prices, or
   alcohol, vape, or adult-item promotion in the channel, website, bot descriptions, or ads.
2. **Never advertise the marketplace** in ads or public posts beyond a mild teaser.
3. **No selfies, no age verification by photo.** Access is consent plus join approval.
4. **ID check at handover is mandatory** for age-restricted items. A driver cannot mark an
   order delivered without confirming it. No unattended drop-offs for age-restricted items.
5. **Privacy:** customer username and phone are never shown to drivers. Exact location and
   spot photos go only to the accepted driver and admins, and are deleted after the retention window.
6. **Scraped content:** only use sources whose terms allow it, respect robots.txt, prefer
   RSS or APIs, and link back instead of copying photos and text.
7. **Vape and nicotine items are blocked** until legal clearance is recorded in `PROJECT_TRUTH.md`.
8. **Legal pages:** the website must link to an Impressum and a privacy policy.

## Roadmap

See `PROJECT_TRUTH.md` section 6.

## Notes for Claude Code

- Start by reading `PROJECT_TRUTH.md`, `SPEC_MARKET_BOT.md`, then the existing code.
- Before large changes, propose the plan, then make small commits.
- Never run against the live channel or group while testing. Use test bots and test chats.
