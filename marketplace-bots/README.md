# Berlin Nights — marketplace bots

Two bots that run **additively** alongside the existing Poster bot and the existing Gatekeeper
bot (`berlin_nights/`, one level up). Neither is touched, deleted, or overridden by anything here.

- **Menu Drop bot** (`src/menu_bot/`): admin enters menus and drivers; posts one menu to the
  private group every 15 minutes and closes the previous one.
- **Ordering bot** (`src/order_bot/`): orders, driver offers, customer/driver relay chat, spot
  photo request, cleanup. Group access itself (consent, selfie vetting, join approval) stays the
  gatekeeper bot's job — this bot only checks live group membership via `get_chat_member`.
- **web/index.html**: landing page that sends visitors to the public channel.

Read the root `PROJECT_TRUTH.md` first (it wins over everything), then this folder's
`SPEC_MARKET_BOT.md` for these two bots' design.

## Status
Code adapted from an earlier draft that wrongly proposed removing the gatekeeper and merging
these into one bot — that proposal was rejected. The access/consent/join-approval/recovery code
duplicating the gatekeeper has been removed; the order/driver/relay/cleanup machinery is
unchanged. 76 passed, 1 skipped against a FAKE Telegram bot. Not yet run against real Telegram.

## Run the tests
```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Test on real Telegram (do this before anything live)
1. Create 2 test bots with @BotFather (Menu Drop, Ordering) and a test private group. The
   existing gatekeeper test bot/chat handles group access as usual.
2. `cp .env.example .env`, fill in test tokens and IDs, set `DRY_RUN=0`.
3. Make the Menu Drop and Ordering bots admins of the test group (Ordering bot only needs to
   read membership, not manage invite links).
4. Start each bot in its own terminal:
   ```bash
   python -m src.menu_bot.main
   python -m src.order_bot.main
   ```
5. With three accounts (admin, driver, customer — customer already a group member via the
   gatekeeper's existing flow) walk through: /newmenu, /adddriver, a drop, an order, offer,
   accept, spot photo, arrived, ID check, delivered, cancel paths, cleanup.
6. Then a 24-48 hour soak test.

Deploy: `deploy/setup.md`. Disaster recovery: `deploy/recovery.md`.

## Hard rules
Public surfaces stay clean. No vape or nicotine items until legal clearance. Delivery needs an
ID check at handover. Drivers never see customer username or phone. Gatekeeper stays the sole
access gate. See the root `PROJECT_TRUTH.md` section 2.
