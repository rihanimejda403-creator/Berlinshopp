# Berlin Nights

Telegram system for a Berlin nightlife brand and a private delivery marketplace.

- **Poster bot**: posts scraped nightlife media to the public channel.
- **Menu Drop bot**: admin enters menus and drivers; posts one menu to the private group every 15 minutes and closes the previous one.
- **Ordering bot**: group access (18+ consent, then join approval), orders, driver offers, customer/driver relay chat, spot photo request, cleanup.
- **web/index.html**: landing page that sends visitors to the public channel.

Read `PROJECT_TRUTH.md` first (rules, decisions, status), then `SPEC_MARKET_BOT.md`.

## Status
Code is complete for the three bots and passes 86 tests against a FAKE Telegram bot.
It has not been run against real Telegram. Do that first (see below).

## Run the tests
```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Test on real Telegram (do this before anything live)
1. Create 3 test bots with @BotFather, a test channel and a test private group.
2. `cp .env.example .env`, fill in test tokens and IDs, set `DRY_RUN=0`.
3. Make the Menu Drop bot and Ordering bot admins of the test group (Ordering bot with "Invite users via link").
4. Start each bot in its own terminal:
   ```bash
   python -m src.poster_bot.main
   python -m src.menu_bot.main
   python -m src.order_bot.main
   ```
5. With three accounts (admin, driver, customer) walk through: /newmenu, /adddriver, a drop, join request, an order, offer, accept, spot photo, arrived, ID check, delivered, cancel paths, cleanup.
6. Then a 24-48 hour soak test.

Deploy: `deploy/setup.md`. Disaster recovery: `deploy/recovery.md`.

## Hard rules
Public surfaces stay clean. No vape or nicotine items until legal clearance. Delivery needs an ID check at handover. Drivers never see customer username or phone. See `PROJECT_TRUTH.md` section 2.
