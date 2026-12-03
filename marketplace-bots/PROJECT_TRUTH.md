# PROJECT TRUTH: marketplace bots (Menu Drop + Ordering)

This file is scoped to this `marketplace-bots/` subfolder only. The root `PROJECT_TRUTH.md`
(one level up) is the single source of truth for the whole project and wins over this file on
any point of conflict. Last updated: 2026-12-03 (v6: driver-linking decision resolved).

**v6 decision:** drivers are linked **per menu item**, decided by the owner — not
self-registration, not a shared pool. See section 8.

**Correction from v4:** v4 of this file proposed removing the gatekeeper bot and its selfie
vetting, and merging menu-drop + ordering into one "Market bot". The owner rejected that —
the gatekeeper bot and its selfie flow **stay in place, unchanged** (currently deactivated,
not deleted). What is actually built here is **additive**: two new bots, the Menu Drop bot and
the Ordering bot, running alongside the existing Poster bot and Gatekeeper bot. See the root
`PROJECT_TRUTH.md` for the overall architecture, compliance checklist and growth plan.

---

## 1. What this subfolder builds

- **Menu Drop bot:** admin enters menus and drivers in its chat; posts one menu to the private
  marketplace group every 15 minutes and closes the previous post.
- **Ordering bot:** a customer taps Order under a menu post (deep link); the bot collects the
  order, offers it to the linked driver, relays the driver's price/time back to the customer,
  and on acceptance shares the exact location with that driver only. ID check at handover,
  cleanup of location/photo after the retention window.

Group access itself (18+ consent, selfie vetting, join approval) is **not** part of this
subfolder — that is the existing gatekeeper bot's job, untouched. The Ordering bot only checks
live group membership (`get_chat_member`) before letting someone place an order.

## 2. Hard rules specific to this subfolder

These are in addition to the root file's hard rules, not a replacement for them:

1. **Never duplicate or bypass the gatekeeper.** No consent flow, no invite links, no join
   approval, no member broadcast/recovery feature in these two bots — that is the gatekeeper's
   job (including its existing `/migrate` recovery feature).
2. **ID check at handover is mandatory** for age-restricted items. The driver cannot mark an
   order delivered without confirming it.
3. **Privacy:** customer username and phone are never shown to drivers — relay only through the
   Ordering bot. Exact location and spot photos go only to the accepted driver and admins, and
   are deleted after the retention window.
4. **Vape and nicotine items are blocked** until legal clearance is recorded in the root
   `PROJECT_TRUTH.md`.

## 3. Architecture (this subfolder)

```
   (existing) POSTER BOT  ----> public channel         [unchanged, not in this subfolder]
   (existing) GATEKEEPER  ----> consent, selfie, join approval, private group access
                                        |  [unchanged, not touched by anything below]
                                        v
   MENU DROP BOT <-- admin enters menus and drivers in its chat
        |-- posts one menu to the group every 15 min
        |-- each post has an Order button (deep link to the Ordering bot)
        v
   ORDERING BOT  checks live group membership -> order form -> offer to linked driver
        |-- driver replies price/time -> relayed to customer -> accept -> exact location shared
        |-- auto request for a photo of the handover spot
        v
   driver delivers in person, checks ID, takes cash
```

**Two new bots, two new processes, two new tokens** (on top of the existing Poster and
Gatekeeper bots and tokens):

| Bot | Job | Why separate |
|---|---|---|
| Menu Drop bot | Admin menu and driver entry, 15-minute scheduler, group posts | Admin-facing, never talks to customers |
| Ordering bot | Orders, driver offers, relay chat, spot photo, cleanup | Customer and driver facing; relies on the gatekeeper for access, not its own member list |

The Menu Drop and Ordering bots share one SQLite database (WAL mode) and never call each
other or the gatekeeper. They coordinate through the database and a deep-link Order button,
and watch each other with heartbeats. Drivers and the seller are normal Telegram accounts, not bots.

## 4. Resilience and recovery

If the private group is lost or a bot is banned, member recovery/migration is handled by the
**gatekeeper's existing `/migrate` feature** (root project), not by these two bots. A banned
Menu Drop or Ordering bot is replaced with a new token; the shared database is untouched and
orders/menus resume once the new token is deployed. The Menu Drop bot pauses drops when it
sees a stale Ordering-bot heartbeat (and vice versa).

## 5. Current state

Code for the Menu Drop and Ordering bots is adapted from an earlier draft that wrongly removed
the gatekeeper; the gatekeeper-duplicating access/consent/join-approval/recovery code has been
stripped out, and the order/driver/relay/cleanup machinery is unchanged. 76 passed, 1 skipped
against a fake Telegram bot (`tests/`). **Nothing has been run against real Telegram yet.**

| Part | Status |
|---|---|
| `src/db` (schema, repo) | Done, tested. SQLite WAL, short write transactions, two-process lock test |
| `src/menu_bot` | Done, tested with fake bot. Wizard, drivers, 15-minute drop, closing old posts, blocked-word rule |
| `src/order_bot` | Done, tested with fake bot. Orders, offers, relay, spot photo, cleanup, bans. No access/consent code (gatekeeper's job) |
| `deploy/` | 2 systemd units, setup.md, recovery.md written, not yet tried on a VPS |
| `web/index.html` | Draft with placeholders. Impressum and privacy pages not written (root concern) |

Known limits: SQLite calls are synchronous inside async handlers (fine at this scale). Telegram
cannot delete messages older than 48h, so a spot photo can stay in a driver's chat or be saved
by the driver. The Ordering bot no longer needs invite-link admin permission (removed with the
access flow) — just enough admin rights to read `get_chat_member`.

## 6. Build phases (in order, this subfolder)

1. **Local setup:** 2 test bots (Menu Drop, Ordering), reuse the existing gatekeeper test bot/chat for access. TODO
2. **Adapt the branch code:** gatekeeper-duplicating access/consent/join-approval/recovery code removed, order/relay/cleanup kept. DONE
3. **Menu Drop bot:** DONE (not yet run on real Telegram).
4. **Ordering bot:** DONE (not yet run on real Telegram).
5. **End-to-end test** on the test group with three accounts (admin, driver, customer — customer
   already a group member via the gatekeeper's existing flow), then a 24-48 hour soak test. TODO, next step
6. **Deploy:** VPS, systemd for the two new bots, alongside the existing Poster/Gatekeeper units. TODO on server
7. **Go live:** swap to live tokens and chat IDs, low volume first. TODO

## 7. Testing and operations (this subfolder)

- Test bots and chats are separate from the live ones, with a separate `.env` file (`BN_ENV_FILE`).
- Unit tests: order state transitions, driver offer/accept, cleanup/retention, bans.
- **Alerts:** the bots message the admin when a menu drop fails, an order offer times out, or
  the other marketplace bot goes silent (stale heartbeat).
- **Admins and drivers** must press `/start` on the Ordering bot once, or Telegram blocks its messages.

## 8. Open decisions (this subfolder)

| Decision | Status |
|---|---|
| Menu Drop bot and Ordering bot as two separate bots, additive to Poster + Gatekeeper | Decided |
| Group access stays the gatekeeper's job; Ordering bot only checks live membership | Decided |
| Member recovery/migration stays the gatekeeper's `/migrate` feature, not duplicated here | Decided |
| Driver linking (how a driver ties to a menu/order) | **Decided: per menu item.** Admin picks the driver + optional backup for each menu item at entry time (`/newmenu` step 5-6, or `/editmenu <id> driver <id>` later). Only that driver/backup are ever offered orders from that item. |
| Ordering bot username (needed for the Order button deep link) | Open |
| Delivery rules (zones, minimum order, fees) | Open |
| Retention window for location and spot photos | Proposed: 24 hours |
| Offer timeout / backup driver | Proposed: 3 minutes, 1 backup driver |
| Whether to sell vapes at all | Open, pending legal advice (root concern) |
| Who the admins and drivers are | Open |

## 9. How to work with this file

- Before any task touching these two bots, read the root `PROJECT_TRUTH.md` first, then this
  file, then `CLAUDE.md` and `SPEC_MARKET_BOT.md`.
- If a request conflicts with the root file's hard rules, or with section 2 above, stop and ask.
- After finishing a phase, update sections 5 and 6 here.
- Small commits. Propose a plan before large changes.
