# SPEC: Marketplace bots (Menu Drop bot + Ordering bot)

Spec for Claude Code. Read the root `PROJECT_TRUTH.md`, this subfolder's `PROJECT_TRUTH.md`,
and `CLAUDE.md` first. If this file conflicts with either, the root file's hard rules win.
Status: adapted and tested against a fake Telegram bot (76 passed, 1 skipped); not yet run on
real Telegram. Last updated: 2026-12-03 (v3: additive to the existing Poster + Gatekeeper bots,
gatekeeper kept — see this subfolder's `PROJECT_TRUTH.md` for the v4 correction).

This subfolder adds TWO new bots, with separate tokens and processes, alongside the existing
Poster bot and Gatekeeper bot (neither touched, both unchanged):

| Bot | Faces | Job |
|---|---|---|
| **Menu Drop bot** | Admin and the group | Admin enters menus and drivers in its chat. Posts one menu to the group every 15 minutes. Closes old posts |
| **Ordering bot** | Customers, drivers, admin | Orders, driver offers, relay chat, spot photo request, order cleanup |

The Poster bot (public channel) and the Gatekeeper bot (group access, selfie vetting) are
separate, existing, unrelated bots — kept exactly as they are.

---

# PART A: Shared design

## A1. How the two bots work together

- They share one SQLite database (WAL mode, short transactions, busy timeout set). Neither calls the other's API.
- Each post's **Order** button is a URL button, a deep link to the Ordering bot:
  `https://t.me/<ORDER_BOT_USERNAME>?start=order_<post_id>`. It must be a URL button, because
  a callback button would go to the Menu Drop bot.
- The Menu Drop bot creates the `menu_posts` row first, builds the link with its id, sends the
  post, then saves `group_message_id`.
- Ownership of tables:
  - Menu Drop bot writes: `menus`, `menu_items`, `menu_posts`, `drivers` (registry).
  - Ordering bot writes: `orders`, `order_items`, `order_events`, `members`, `bans`, driver `status` and `reachable`.
- Each bot writes a heartbeat row every minute. If the other bot's heartbeat is older than 5 minutes, it alerts the admin.
- Failure isolation: if the Menu Drop bot is down, running orders continue. If the Ordering bot
  is down, menus stop being posted (the Menu Drop bot sees the stale heartbeat and pauses drops).
- Neither bot calls or shares state with the gatekeeper bot. Group access stays entirely the
  gatekeeper's responsibility (see C1).

## A2. Roles

- **Admin/seller:** creates menus, registers drivers (Menu Drop bot), manages orders and bans (Ordering bot). IDs in `ADMIN_IDS`.
- **Driver:** registered by an admin by Telegram ID, then presses `/start` on the Ordering bot once (this sets `reachable`). Uses `/online` and `/offline` there.
- **Customer:** a member of the private group. Orders only through the Ordering bot's private chat, never in the group.

## A3. Key design decisions

1. **Relay chat, not a real group.** Telegram bots cannot create chats. The Ordering bot relays
   messages between customer and driver for each order. Neither sees the other's username or number.
2. **Orders are filled in the Ordering bot's private chat**, opened from the post's button. Nothing personal is posted in the group.
3. **The driver sees the approximate area first.** The exact location and the spot photo
   are shown only after the driver accepts.
4. **In-person handover only.** No unattended drop-offs for age-restricted items. The photo
   of the spot is to find the entrance, not to leave goods.
5. **Cash on delivery.** The bot calculates the total and does not process payments.
6. **ID check is enforced by the flow:** the driver cannot mark an order delivered without
   confirming "ID checked", and both sides get a reminder before handover.

## A4. Order state machine

```
draft -> submitted -> offered -> accepted -> spot_photo_requested
      -> photo_received -> on_the_way -> arrived -> delivered
Any state -> cancelled | expired | failed (with reason)
```
Invalid transitions must be rejected in code. Every transition writes a row to `order_events`.

## A5. Data model (SQLite)

| Table | Fields (main) | Written by |
|---|---|---|
| `drivers` | telegram_id, name, status (online/offline), reachable, active | Menu bot (registry), Ordering bot (status, reachable) |
| `menus` | id, title, photo_file_id, area, driver_id, backup_driver_id, window_start, window_end, status, last_posted_at | Menu bot |
| `menu_items` | id, menu_id, name, price | Menu bot |
| `menu_posts` | id, menu_id, group_message_id, posted_at, closed_at | Menu bot |
| `members` | telegram_id, joined_at, status (approved, banned) — Ordering bot's own bookkeeping of who has ordered/been banned, not a gatekeeper replacement | Ordering bot |
| `orders` | id, menu_id, post_id, customer_id, driver_id, status, total, area_label, location_note, spot_photo_file_id, created_at, closed_at | Ordering bot |
| `order_items` | order_id, item_id, quantity, price | Ordering bot |
| `order_events` | order_id, from_status, to_status, actor, reason, at | Ordering bot |
| `bans` | telegram_id, reason, at | Ordering bot |
| `bot_heartbeat` | bot_name, at | Both |

The gatekeeper bot's `applications` table (selfie vetting) is a separate, untouched table in
the same project — not part of this subfolder's schema and not deleted.

## A6. Privacy and security rules

- Customer username and phone are never shown to the driver. Everything goes through the Ordering bot.
- Exact location and spot photo are visible only to the accepted driver and admins.
- Relay message contents are not logged. Metadata only.
- Spot photos and locations are deleted after the retention window. The privacy policy says so.
- Only `ADMIN_IDS` can manage menus, drivers and bans. Only the linked driver can act on an order.
- Callback data carries the order id and is checked against the acting user's role and the current state.
- A driver cannot accept an order that is not offered to them.
- Rate limits and the one-open-order rule protect against spam and fake orders.
- Group posts stay non-explicit (hard rule 10).
- Vape and nicotine items stay blocked until legal clearance (`PROJECT_TRUTH.md` section 9).

## A7. Config (`.env`)

`MENU_BOT_TOKEN`, `ORDER_BOT_TOKEN`, `ORDER_BOT_USERNAME`, `MARKET_CHAT_ID`, `ADMIN_IDS`,
`DROP_INTERVAL_MIN=15`, `OFFER_TIMEOUT_SEC=180`, `CLEANUP_AFTER_HOURS=24`, `DB_PATH`.
Test and live use separate files.

---

# PART B: Menu Drop bot

Admin in the private group (post and edit messages permission). It does not talk to customers.
If a non-admin messages it, it replies with a link to the Ordering bot.

## B1. Admin: create a menu (private chat wizard)
`/newmenu` asks in order:
1. Title (neutral, non-explicit wording)
2. Photo (optional)
3. Items: name and price per line, e.g. `Item name - 25`
4. Delivery area/zone (text)
5. Linked driver (buttons listing registered, reachable drivers) and optional backup driver
6. Active window (hours when it may be posted)
7. Confirm and save (status `active`)

Other commands: `/menus`, `/editmenu <id>`, `/pause <id>`, `/resume <id>`, `/deletemenu <id>`,
`/adddriver <telegram_id> <name>`, `/drivers`, `/removedriver <id>`, `/status` (next drop, eligible menus, last heartbeat of the Ordering bot).

## B2. Scheduler: one menu every 15 minutes
- Job runs every `DROP_INTERVAL_MIN` minutes (default 15).
- Picks the next menu in round-robin among menus that are `active`, inside their active window,
  and whose linked driver is `online`. Skips otherwise and logs the reason.
- Creates the `menu_posts` row, then posts to `MARKET_CHAT_ID` with photo, title, items with
  prices, area, and the **Order** URL button (deep link to the Ordering bot).
- When the next post drops, the previous post is closed: the button is removed and the text
  edited to "closed", and `closed_at` is set.
- If nothing is eligible, it alerts the admin once (no spam). If the Ordering bot heartbeat is stale, drops pause and the admin is alerted.
- Dry-run mode logs instead of posting.

---

# PART C: Ordering bot

Needs admin rights in the private group, only enough to call `getChatMember`. It never posts
menus and never manages invite links.

## C1. Group access — decided: the gatekeeper bot's job, not this bot's

**This section previously (v4) proposed the Ordering bot handling consent, invite links and
join approval itself, replacing the gatekeeper. That was rejected.** The existing gatekeeper
bot keeps doing all of that — 18+ consent, selfie vetting, invite link, join approval — exactly
as it does today, unchanged.

The Ordering bot's only involvement with access is: when a customer tries to order, check they
are a current group member via `getChatMember` (see C2). If they are not, point them at the
gatekeeper bot to request access. The Ordering bot has no consent text, no invite-link
creation, no join-request handling, and no `/recover` broadcast — recovery/migration if the
group is lost is the gatekeeper's existing `/migrate` feature.

## C2. Customer: place an order
1. Taps **Order** under a post, which opens the Ordering bot with `order_<post_id>`.
2. Bot checks the post is still open, the user is currently in the group (`getChatMember`), and not banned by the Ordering bot. If not in the group, it points them at the gatekeeper bot; if banned, it refuses with a short reason.
3. Item picker with buttons (+/- quantity) from the menu, then a running total.
4. Location: the user sends a Telegram location or types an address. The bot stores it as a note and an approximate area label for the driver offer.
5. Summary and confirm. Status becomes `submitted`.
6. Limits: one open order per customer at a time, cooldown after cancellations.

## C3. Driver: offer, accept
1. Driver pressed `/start` once (sets `reachable`) and uses `/online` and `/offline`.
2. Bot sends the linked driver the offer: items, total, **approximate area only**, with **Accept / Decline**.
3. Timeout (default 3 minutes): the offer goes to the backup driver, or the order expires and the customer is told.
4. **Accept:** status `accepted`, the exact location is shown to the driver, and the relay opens.
5. **Decline:** goes to the backup driver, or the customer is told it failed.

## C4. Relay chat and spot photo (automatic after acceptance)
- Bot tells both sides the order is accepted and the relay is open.
- Bot immediately asks the customer: *"Send a photo of the handover spot (entrance, door or
  landmark). Have your photo ID ready."* Status becomes `spot_photo_requested`.
- The photo is forwarded to the driver through the bot. Status becomes `photo_received`.
- Reminder to the driver: *"Check photo ID. Do not hand over if the buyer is under 18, has no ID, or the ID does not match."*
- Driver buttons: **On my way**, **Arrived**, **Delivered (ID checked)**, **Cancel (reason)**.
- Relay messages are forwarded only, never stored. The relay closes when the order is delivered or cancelled.

## C5. Close out and cleanup
- Delivered: status `delivered`, relay closed, customer gets a short thank-you.
- Cancelled or expired: relay closed, both notified, reason logged.
- Cleanup job: deletes stored location notes and photo `file_id`s after `CLEANUP_AFTER_HOURS`. Keep only order id, menu id, total, timestamps, status.

## C6. Admin commands (Ordering bot)
`/orders`, `/order <id>`, `/cancelorder <id>`, `/ban <telegram_id>`, `/unban <telegram_id>`,
`/members` (count). Group recovery/migration is the gatekeeper's `/migrate`, not here.

---

# Build steps for Claude Code

0. Set up the shared db layer (WAL, busy timeout, repo functions, heartbeat). Gatekeeper code
   and its `applications` table are untouched, outside this subfolder.
1. Menu Drop bot: admin wizard, driver registry, menu CRUD.
2. Menu Drop bot: scheduler with round-robin, windows, driver-online check, closing old posts, deep-link button.
3. Ordering bot: `/start` plus a live `getChatMember` check (no access flow of its own — see C1).
4. Ordering bot: customer order flow from the deep link.
5. Ordering bot: driver `/start`, `/online`, `/offline`, offers, accept or decline, timeout and backup.
6. Ordering bot: relay, automatic spot photo request, status buttons, ID check confirmation.
7. Cleanup job, heartbeats, admin alerts.
8. End-to-end test with admin, driver and customer accounts on a test group, with both bots running.
9. Dry-run mode and unit tests for the state machine.

# Test checklist

- [ ] Menu bot rotates menus every interval, skipping paused, out-of-window, or offline-driver menus.
- [ ] Old posts are closed when the next one drops, and ordering from a closed post is refused.
- [ ] The Order button opens the Ordering bot with the right post.
- [ ] A user who is not in the group, or is banned, cannot order.
- [ ] A user not in the group is pointed at the gatekeeper bot, not given an access flow by the Ordering bot.
- [ ] Driver offer shows only the approximate area.
- [ ] Accept opens the relay and triggers the spot photo request automatically.
- [ ] Offer timeout moves to the backup driver or expires.
- [ ] "Delivered" cannot be pressed without confirming the ID check.
- [ ] Customer and driver cannot see each other's username or number.
- [ ] Cleanup removes location notes and photo references after the window.
- [ ] Invalid state transitions are rejected, and duplicate taps do not create duplicate orders.
- [ ] Stopping one bot triggers the heartbeat alert from the other. Running orders continue if only the Menu bot is down.
- [ ] Both bots can write to the database at the same time without "database is locked" errors.

# Open decisions

| Decision | Status |
|---|---|
| Group access | Decided: stays the gatekeeper bot's job, not rebuilt in the Ordering bot |
| Driver linking (how a driver ties to a menu/order) | Decided: per menu item, chosen by the admin at menu-entry time (A5 data model; wizard step 5-6) — not self-registration, not a shared pool |
| Offer timeout and number of backup drivers | Proposed: 3 min, 1 backup |
| Retention window for location and photo | Proposed: 24 hours |
| Menu post lifetime | Proposed: closed when the next menu posts |
| Delivery area rules (zones, minimum order, fees) | Open |
| Which menus include age-restricted items (ID check mandatory) | Open |
| Vapes and nicotine items | Blocked until legal clearance |
| Driver payment and records | Open |


## Implementation notes

- Handlers are thin. Logic lives in `src/menu_bot/service.py` and `src/order_bot/service.py`, which take a `bot` object so tests use a fake bot.
- All SQL is in `src/db/repo.py`. Status changes use compare-and-set (`transition`), so double taps and races are rejected.
- Heartbeat rows: written every 60s, stale after 300s. The Menu Drop bot pauses drops while the Ordering bot is stale and alerts admins once.
- Cleanup deletes location, address note and spot photo (and the driver-chat messages holding them) after `CLEANUP_AFTER_HOURS`. Telegram cannot delete messages older than 48h.
- Vape and nicotine keywords are rejected in the menu wizard unless `ALLOW_NICOTINE_ITEMS=1`.
- Open: verify join-request flow, bot permissions and message deletion on real test chats.
