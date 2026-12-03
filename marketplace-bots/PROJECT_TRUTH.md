# PROJECT TRUTH: Berlin Nights

Single source of truth. If another file or a chat disagrees with this one, this file wins.
Update it first whenever a decision changes. Last updated: 2026-12-03 (v4).

Changes in v4: the marketplace is run by two separate bots, the Menu Drop bot and the
Ordering bot. The gatekeeper bot and the selfie vetting stay removed. See `SPEC_MARKET_BOT.md`.

---

## 1. What we are building

A Berlin nightlife media brand on Telegram, with a private delivery marketplace behind it.

- **Public channel (the funnel):** automated nightlife content (news, club and event
  info, street party mood) posted on a schedule. Strictly clean. Nothing sold here.
- **Website:** a clean landing page and an SEO event and guide site that sends visitors to the channel.
- **Private marketplace group (the business):** free to join. A menu is posted automatically
  every 15 minutes. Each post has an Order button. Orders go to the delivery driver linked
  to that menu, who delivers in person, checks ID, and takes cash.
- **Monetization:** product sales only. No membership fee for now.

## 2. Hard rules (never break)

1. **Public surfaces stay clean:** channel posts, channel name and description, bot
   descriptions, website, ads, social profiles. No product names, prices, explicit
   wording or images, and no alcohol, vape or adult-item promotion.
2. **Never advertise the marketplace.** Telegram Ads and most ad networks ban alcohol,
   tobacco/vapes, adult content and anything of dubious legality. Ads promote the nightlife channel only.
3. **Access control:** members enter through an 18+ consent in the Ordering bot and a link
   that requires join approval (proposed, see `SPEC_MARKET_BOT.md` part C1). No selfie is collected.
4. **ID check at handover is mandatory** for age-restricted items. There is no other age
   verification, so this is the real legal check. The driver cannot mark an order
   delivered without confirming it. No unattended drop-offs for age-restricted items.
5. **Privacy:** customer username and phone are never shown to drivers. All contact goes
   through the Ordering bot relay. Exact location and spot photos are visible only to the
   accepted driver and admins, and are deleted after the retention window. The privacy policy must say this.
6. **Scraped content:** respect each source's terms and robots.txt. Prefer RSS and official
   APIs. Store a short rewritten summary plus the source link. Do not copy articles or photos wholesale.
7. **Secrets:** tokens and chat IDs live only in `.env`, never in code or git.
8. **Test before live:** every change runs against test bots and test chats first.
9. **Legal pages exist:** Impressum and privacy policy are on the website before launch.
10. **Group hygiene:** no explicit material in the marketplace group, no sharing of invite
    links, and anyone who leaks access is banned. Reports are the main way groups get shut down.

## 3. Architecture

```
Sources (RSS / APIs / sites)
        |
   scraper (cron, every 30 min)
        |
   SQLite media_queue  <---- manual adds (/add)
        |
   caption formatter (optional LLM, fixed template)
        |
   POSTER BOT ----> public channel (nightlife posts + occasional mild teaser)
                         |
                  website / ads / social
                         |
                         v
   ORDERING BOT  /start -> 18+ consent -> join-request link -> admin approves -> private group

   MENU DROP BOT <-- admin enters menus and drivers in its chat
        |-- posts one menu to the group every 15 min
        |-- each post has an Order button (deep link to the Ordering bot)
        v
   ORDERING BOT  order form -> offer to linked driver -> accept -> relay chat
        |-- auto request for a photo of the handover spot
        v
   driver delivers in person, checks ID, takes cash
```

**Three bots, three tokens, three processes:**

| Bot | Job | Why separate |
|---|---|---|
| Poster bot | Posts queue items to the public channel, runs the teaser | If Telegram restricts it, the marketplace survives |
| Menu Drop bot | Admin menu and driver entry, 15-minute scheduler, group posts | Admin-facing, never talks to customers |
| Ordering bot | Access, orders, driver offers, relay chat, spot photo, cleanup | Customer and driver facing, holds the member list |

The Menu Drop and Ordering bots share one SQLite database (WAL mode) and never call each
other. They coordinate through the database and a deep-link Order button, and watch each
other with heartbeats. Drivers and the seller are normal Telegram accounts, not bots.

**Hosting:** one VPS (Germany, Ubuntu 24.04). Hostinger KVM 1 is enough for bots plus a
static site. KVM 2 if the site runs a CMS or the scraper needs Playwright. Prefer hosting the
website separately from the bots. systemd keeps all bots alive, cron runs the scraper,
SQLite holds the data with a daily backup. Code lives in a private GitHub repo.

## 4. Resilience and recovery

**Key fact:** an invite link only matters at the moment of joining. A member who has joined
stays in the group even after the link expires. The channel and the group are separate
chats, so a ban on the channel does not remove the group or its members.

**What can still take the group down**
- Telegram bans or deletes the group itself (usually after reports).
- The owner account is restricted or lost.
- The Ordering bot is banned (no orders, no member contact). The Menu Drop bot pauses drops when it sees the stale heartbeat.
- The Menu Drop bot is banned (no new menu posts). Running orders continue.

**Protections**
- **Member list:** the Ordering bot stores the Telegram ID of everyone who started it. If the
  group dies, `/recover` messages them an invite to a replacement group. Members who never
  pressed `/start` cannot be reached, so require it.
- **Backup group:** keep an empty, ready backup group, with both bots already admin.
- **Second admin:** at least one more trusted admin and group co-owner.
- **Bot separation:** a ban on one bot does not take down the others. A banned bot is replaced with a new token, and the database is untouched.
- **Daily database backup** stored off the VPS.
- **Recovery runbook** (to write in `deploy/recovery.md`): switch `MARKET_CHAT_ID`,
  replace a banned bot, message members, restore the database.

## 5. Current state

Updated 2026-12-03. Code for the Poster bot, Menu Drop bot and Ordering bot is written and covered by
86 automated tests. **The tests use a fake Telegram bot. Nothing has been run against real Telegram yet.**
Wrong API usage (permissions, message formats, join-request behaviour) can only show up in the test run
on real test bots and chats (phase 7).

| Part | Status |
|---|---|
| `src/db` (schema, repo) | Done, tested. SQLite WAL, short write transactions, two-process lock test |
| `src/menu_bot` | Done, tested with fake bot. Wizard, drivers, 15-minute drop, closing old posts, blocked-word rule |
| `src/order_bot` | Done, tested with fake bot. Access, orders, offers, relay, spot photo, cleanup, bans, recover |
| `src/poster_bot`, `scraper.py` | Poster done. Scraper is a skeleton with no sources |
| `deploy/` | systemd units, scraper cron, backup script, setup.md, recovery.md written, not yet tried on a VPS |
| `web/index.html` | Draft with placeholders. Impressum and privacy pages not written |

Known limits: SQLite calls are synchronous inside async handlers (fine at this scale). Telegram cannot
delete messages older than 48h, so a spot photo can stay in a driver's chat or be saved by the driver.
The Ordering bot must be group admin with invite permission.

Not started: caption formatter, real scraper sources, SEO site, Impressum and privacy pages.

## 6. Build phases (in order)

Status: DONE = written and tested with the fake bot, TODO = not started.

1. **Local setup:** 3 test bots, a test channel, a test group, accounts for admin, driver and customer. TODO
2. **Clean the repo:** gatekeeper and selfie code removed, Poster bot split out. DONE
3. **Poster bot + scraper:** Poster DONE; scraper sources TODO (RSS or official APIs first, duplicate protection by `source_url`, dry-run mode exists).
4. **Caption formatter:** fixed template, optional LLM. TODO
5. **Menu Drop bot:** DONE (not yet run on real Telegram).
6. **Ordering bot:** DONE (not yet run on real Telegram).
7. **End-to-end test** of both marketplace bots on the test group with three accounts, then a 24-48 hour soak test. TODO, next step
8. **Website:** landing page, event calendar, guides, Impressum, privacy policy. Landing draft only
9. **Deploy:** VPS, systemd for all bots, cron for the scraper, backups, alerts. Files written, TODO on server
10. **Go live:** swap to the live tokens and chat IDs. Start at low volume. TODO
11. **Growth:** free channels first, then a small Telegram Ads test (see section 8). TODO

## 7. Testing and operations

- Test bots and chats are separate from the live ones, with separate `.env` files.
- `/dropnow` forces a channel post. Dry-run mode logs without posting.
- Unit tests: duplicate detection, caption formatting, order state transitions.
- Review the first week of channel posts by hand before full automation.
- **Channel posting rate:** start at 5-10 posts a day. The 15-minute interval is a setting
  and is likely to get the public channel muted. The 15-minute drops are meant for the private group (Menu Drop bot).
- **Alerts:** the bots message the admin when a queue is empty, a post fails, an order times out, or the other marketplace bot goes silent.
- **Admins and drivers** must press `/start` on the Ordering bot once, or Telegram blocks its messages.

## 8. Growth plan

Findings checked in Dec 2026, to be re-verified before spending:

- Telegram Ads bans drugs, alcohol and tobacco, adult and shocking content, and anything of
  dubious legality in every cabinet. If a destination falls in a banned category, rewriting the creative won't help.
- Reseller entry is roughly 250-500 EUR. The self-serve Gram cabinet starts around 20 Gram. Telegram only publishes the minimum CPM.
- Channels can be rejected for basics: no post in two weeks, missing profile image or description, language mismatch.

**Order of work**
1. Weeks 1-4: channel content, simple website, free channels (short videos, promoter and club
   partnerships, QR stickers and flyers in Berlin, cross-promotion with Berlin nightlife channels).
2. Month 2: small Telegram Ads test (about 250-500 EUR), nightlife-only message, measure cost per subscriber.
3. Ongoing: SEO (long-tail searches like "techno events Berlin this weekend"), then the mild marketplace teaser once the channel is established.

## 9. Compliance checklist (Germany)

- [ ] Gewerbeanmeldung (business registration), VAT and bookkeeping for all sales.
- [ ] Alcohol: licensing and delivery rules checked. ID check at handover.
- [ ] **Vapes and nicotine: tobacco tax, licensing and advertising rules checked with a lawyer or Zoll BEFORE selling.** Highest legal risk in the plan. Blocked in the bots until cleared.
- [ ] Drivers: employment or freelance status, insurance, and how they are paid.
- [ ] Impressum and privacy policy online (covers location, spot photo and relay handling, and deletion).
- [ ] Sales log and cash records.
- [ ] Group rules published and enforced (rule 10).

## 10. Open decisions

| Decision | Status |
|---|---|
| Menu Drop bot and Ordering bot as two separate bots | Decided |
| Group access method: 18+ consent plus manual join approval, or an open invite link | Proposed: consent plus join approval |
| Names for channel, bots, website and domain (Ordering bot username is needed for the Order button) | Open |
| First scraper sources (events, news, clubs) | Open |
| LLM for captions or plain templates | Open |
| Delivery rules (zones, minimum order, fees) | Open |
| Retention window for location and spot photos | Proposed: 24 hours |
| Whether to sell vapes at all | Open, pending legal advice |
| Who the admins, drivers and second owner are | Open |
| Website on the same VPS or separate | Open (separate recommended) |
| Where off-server backups are stored | Open |

## 11. How to work with this file

- Before any task, read this file, then `CLAUDE.md`, then the relevant spec.
- If a request conflicts with section 2, stop and ask.
- After finishing a phase, update sections 5 and 6 here.
- Small commits. Propose a plan before large changes.
