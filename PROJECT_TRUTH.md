# PROJECT TRUTH: Berlin Nights

Single source of truth. If another file or a chat disagrees with this one, this file wins.
Update it first whenever a decision changes. Last updated: 2026-12-03 (v8: resolved how a
driver is linked to an order — per menu item, decided by the owner).

**v7 correction:** a draft spec (`marketplace-bots/PROJECT_TRUTH.md` v4, on an unmerged branch)
proposed deleting the gatekeeper bot and its selfie vetting, and merging menu-drops and
ordering into one "Market bot". The owner rejected that. What is actually being added: the
**Menu Drop bot** and the **Ordering bot**, as two new, separate bots, alongside the Poster bot
and the Gatekeeper bot — both of which stay exactly as they are. The gatekeeper bot is
currently **deactivated** (per the owner) but its code and systemd unit are **not deleted**.

**v8 decision:** drivers are linked **per menu item**, not self-registered and not a shared
pool. The admin assigns one driver (plus an optional backup) to each menu item at the moment
they enter it into the Menu Drop bot — only that driver and its backup ever see orders placed
against that specific item. The `marketplace-bots/` code already built this way (see section 6);
no architecture change was needed, only confirming and documenting the decision.

---

## 1. What we are building

A Berlin nightlife media brand on Telegram, with a private marketplace behind it.

- **Public channel (the funnel):** automated nightlife content (news, club and event
  info, street party mood) posted on a schedule. Strictly clean. Nothing sold here.
- **Website:** a clean landing page and an SEO event and guide site that sends visitors to the channel.
- **Private marketplace group (the business):** free to join, vetted manually by the
  gatekeeper bot (currently deactivated, kept in place). Promos for techno/BDSM-style clothing,
  toys, and age-restricted items (alcohol, vapes) are posted here.
- **Menu Drop bot (new, additive):** an admin/seller inputs a menu into the bot's own chat; the
  bot reformats it into an eye-catching, styled post (fixed template for v1, LLM optional
  later) and drops it into the private marketplace group on a schedule (15-minute cadence,
  reusing the project's existing menu-drop design — the gatekeeper's manual/scheduled `/drop`
  stays as-is and independent; this is a second, automated drop mechanism alongside it, not a
  replacement).
- **Ordering bot (new, additive):** a customer taps Order under a Menu Drop bot post; the bot
  holds the order, posts it into the linked driver's own chat with the bot, the driver replies
  with a price and delivery time, the bot relays that back to the customer for approval, and on
  approval shares the customer's exact location with the accepted driver only (never
  username/phone directly — always through the bot's relay). Location is deleted after the
  retention window. Payment is on delivery, with an ID check.
- **Monetization:** product sales only. No membership fee for now (a paid VIP tier is a possible later add-on).

## 2. Hard rules (never break)

1. **Public surfaces stay clean:** channel posts, channel name and description, bot
   descriptions, website, ads, social profiles. No product names, prices, explicit
   wording or images, and no alcohol, vape or adult-item promotion.
2. **Never advertise the marketplace.** Telegram Ads and most ad networks ban alcohol,
   tobacco/vapes, adult content and anything of dubious legality. Ads promote the nightlife channel only.
3. **Vetting before access:** consent, then a selfie, then manual admin approval, then a
   single-use invite link (`member_limit=1`, short expiry). The consent text states the 18+ requirement.
4. **Selfies are personal data (GDPR):** never save to disk or the database. Forward to
   admins only, delete every copy right after the decision. Store only Telegram ID,
   status and timestamps. Admins never screenshot or save them. The privacy policy must say this.
5. **A selfie does not prove age.** The real legal check is ID at handover for alcohol and vapes. Never skip it.
6. **Scraped content:** respect each source's terms and robots.txt. Prefer RSS and official
   APIs. Store a short rewritten summary plus the source link. Do not copy articles or photos wholesale.
   Instagram only through the official Graph API (its terms forbid scraping the website).
   Telegram only through public channel previews (`t.me/s/<handle>`).
7. **Secrets:** tokens and chat IDs live only in `.env`, never in code or git.
8. **Test before live:** every change runs against test bots and test chats first.
9. **Legal pages exist:** Impressum and privacy policy are on the website before launch.
10. **Group hygiene:** no explicit material in the marketplace group, no sharing of invite
    links, and anyone who leaks access is banned. Reports are the main way groups get shut down.
11. **Never delete or replace the gatekeeper bot.** It is currently deactivated, not deleted.
    New bots (Menu Drop, Ordering) never duplicate its consent/selfie/vetting/invite flow and
    never share state with it — they run independently, side by side.

## 3. Architecture

```
Sources (RSS / Instagram Graph API / public Telegram channels)
        |
   scraper (cron, every 30 min, robots.txt checked)
        |
   content filter (rule 1) -> flagged items wait for an admin
        |
   SQLite media_queue  <---- manual adds (/add)
        |
   caption formatter (fixed template; LLM optional later)
        |
   POSTER BOT ----> public channel (every N minutes + occasional mild teaser)
                         |
                  website / ads / social
                         |
   GATEKEEPER BOT <---- teaser link / website "Members access"  [currently deactivated]
        |  consent -> selfie -> admin approve/reject
        v
   single-use invite ----> private marketplace group
                                   |                 ^
                         seller (human profile)      |
                                   |         (admin/seller input)
                            delivery, ID check, cash  |
                                   |            MENU DROP BOT
                                   |            posts styled menu, every 15 min
                                   |                  |
                                   |            Order button (deep link)
                                   v                  v
                              ORDERING BOT: holds order -> driver's chat (price, time)
                                   -> relay price/time to customer -> approval
                                   -> exact location shared with accepted driver only
```

**Four bots, four tokens, four processes:**

| Bot | Job | Why separate |
|---|---|---|
| Poster bot | Posts queue items to the public channel, runs the teaser | If Telegram restricts it, the marketplace survives |
| Gatekeeper bot | Consent, selfie, admin approval, invite links, recovery messages. Currently deactivated, kept in place | Holds the member vetting flow, no public posting |
| Menu Drop bot (new) | Admin/seller inputs a menu; bot formats it and drops it into the private group on a schedule | Admin-facing, never talks to customers or drivers; independent of the gatekeeper |
| Ordering bot (new) | Customer order -> driver price/time offer -> customer approval -> location shared with accepted driver only | Customer/driver-facing; relies on live group membership, not its own vetting flow |

The seller is a normal human Telegram account, not a bot. The Menu Drop and Ordering bots
share their own SQLite tables (not the gatekeeper's `applications` table) and never call the
gatekeeper's API or override its behavior.

**Hosting:** one VPS (Germany, Ubuntu 24.04, 2 GB RAM, around 4-8 EUR/month).
systemd keeps both bots alive, cron runs the scraper, SQLite holds the data with a daily backup.
The same VPS serves the landing site **berlindelivery.shop** (nginx + Let's Encrypt) and runs the
**chief of staff** (Claude Code as a read-only user `cos`: daily report + 15-minute health alerts on Telegram).
Setup: `VPS_SETUP.md`.

## 4. Resilience and recovery

**Key fact:** an invite link only matters at the moment of joining. A member who has joined
stays in the group even after the link is used up or expires. The channel and the group are
separate chats, so a ban on the channel does not remove the group or its members.

**What can still take the group down**
- Telegram bans or deletes the group itself (usually after reports).
- The owner account is restricted or lost.
- The gatekeeper bot is banned, which removes the way to contact members.

**Protections**
- **Member list:** the database keeps every approved Telegram ID. If the group is lost, the
  gatekeeper bot sends those users an invite to a replacement group (`/migrate`).
  If Telegram removed it for a rules violation, fix the cause first (see runbook).
- **Backup group:** keep an empty, ready backup group, with the bot already admin.
- **Second admin:** at least one more trusted admin and group co-owner, so one lost account does not lose the group.
- **Bot separation:** the poster and gatekeeper stay separate, so a ban on the public side does not cut member contact.
- **Daily database backup** stored off the VPS. The member list is the most valuable asset.
- **Recovery runbook:** `deploy/recovery.md`.

## 5. Current state

Rebuilt from scratch on 2026-12-01. 60 unit tests pass. Nothing has run against real Telegram yet.

| File | Status |
|---|---|
| `berlin_nights/poster.py` | Poster bot: scheduled posts, dry-run to admins, teaser, empty/failure alerts, review commands, `/review` cards with Approve / Skip buttons |
| `berlin_nights/gatekeeper.py` | Gatekeeper bot: consent, selfie (no storage, auto-delete), approve/reject, single-use invites, `/invite`, `/reset`, `/ban`, `/migrate`, leaked-link detection |
| `berlin_nights/drops.py` | Menu drops for the private group, run by the gatekeeper bot: `/drop` (text or photo caption) -> draft + preview -> Post now / Discard / `/schedule`; `/drops`, `/redrop`. Stored in `group_drops`. Blocked if `content_filter.check_group` hits (rule 10) |
| `berlin_nights/digest.py` | Daily report to admins from the poster bot (`DIGEST_HOUR`, `/digest`): posts, queue, members, drops, scraper and backup health, "Needs you" list. Counts only |
| `CHIEF_OF_STAFF.md`, `cos.cmd` | Operating prompt for Claude Code on the laptop: daily routine, what it may do alone vs. ask first, status report format. Notes in `STATUS.md` (not committed) |
| `berlin_nights/scraper.py` + `sources/` | RSS, public Telegram channels (`t.me/s`), Instagram Graph API. robots.txt check, dedup by normalised URL, age limit |
| `berlin_nights/content_filter.py` | Rule 1 guard: flags alcohol, vape, adult, drug and sales wording for manual review |
| `berlin_nights/db.py`, `config.py` | Shared SQLite storage (`media_queue`, `applications`, `review_messages`, `kv`, `group_drops`) and settings loader (two tokens) |
| `berlin_nights/backup.py`, `deploy/` | Backup, systemd units, crontab, logrotate, recovery runbook. `update.sh` rolls back by itself if server tests fail. `deploy/vps.ps1`: laptop -> VPS (SSH setup, install, server `.env` edit, deploy, status, logs). `deploy/CLAUDE_DEPLOY.md`: step-by-step first deploy for Claude Code (Hostinger VPS, test bots first) |
| `tests/` | Dedup, captions, filter, invite logic, parsers, bot flows with a fake bot |
| `site/`, `deploy/site.sh`, `deploy/nginx/`, `berlin_nights/site_render.py` | Landing page, Impressum, privacy (draft) for berlindelivery.shop. Personal details only in the server's `/etc/berlin-nights/site.env`. No cookies, no tracking, IP-free access logs |
| `deploy/cos/` | Chief of staff on the VPS: `collect.sh` (facts), `run.sh` (report via Claude Code / health check), `cos` command, systemd timers |
| `berlin_nights/telegram_check.py`, `notify.py`, `retention.py`, `deploy/tg.sh` | Telegram setup check and ID finder; admin messages with bot fallback; deletes rejected/unfinished requests after 90 days (privacy policy) |
| `VPS_SETUP.md` | One guide: DNS, install from git, Telegram, website, chief of staff |
| `marketplace-bots/` (new, additive, not yet deployed) | Menu Drop bot (`src/menu_bot/`) and Ordering bot (`src/order_bot/`), adapted from an unmerged branch that wrongly proposed removing the gatekeeper. That access/consent/join-approval/recovery code has been stripped out (it duplicated the gatekeeper and its `/migrate`); the order/driver-offer/relay/cleanup machinery is unchanged. 76 passed, 1 skipped against a fake Telegram bot. Not yet run against real Telegram, not yet deployed, not merged into `berlin_nights/`'s package layout |

Not started: real sources, website, Impressum and privacy pages, live Telegram testing (poster
and gatekeeper); real-Telegram testing and VPS deployment of the Menu Drop and Ordering bots.

## 6. Build phases (in order)

1. **Local setup:** 2 test bots, a test channel, a test group, a second Telegram account for testing. ← NEXT
2. ~~**Split the bots**~~ Done in code.
3. **Scraper:** code done. Add real sources one at a time.
4. **Caption formatter:** fixed template done, dry-run done, review buttons done. LLM optional.
4b. ~~**Menu drops**~~ Done in code (gatekeeper `/drop`). Test with the test group in phase 5.
5. **Gatekeeper test:** full flow on a second account (consent, selfie, approve, invite, join, `/invite`, `/reset`), plus menu drops (`TESTING.md` 4b).
6. **Content soak test:** 24-48 hours on the test channel with manual review of each post.
7. **Website:** landing page, Impressum and privacy draft done in code (`site/`). Legal review, event calendar and guides open.
8. **Deploy:** VPS, systemd for both bots, cron for the scraper, backups, alerts (files ready in `deploy/`).
9. **Go live:** swap to the live tokens and chat IDs. Start at low volume.
10. **Growth:** free channels first, then a small Telegram Ads test (see section 8).
11. **Menu Drop bot + Ordering bot (new, additive):** code adapted and unit-tested (fake bot).
    NEXT: real-Telegram test against test bots/test chats (never the live group), confirm
    coexistence with the gatekeeper's existing `/drop`, then VPS deployment — none of this
    touches the live poster/gatekeeper or live group without a separate go-ahead.

## 7. Testing and operations

- Test bots and chats are separate from the live ones, with separate `.env` files (`BN_ENV_FILE`).
- `/dropnow` forces a post. `DRY_RUN=true` (default) sends posts to the admins instead of the channel.
- `AUTO_APPROVE=false` (default) means every scraped item needs `/approve`. Flagged items always do.
- Unit tests: duplicate detection, caption formatting, invite logic.
- Review the first week of posts by hand before full automation.
- **Posting rate:** start at 5-10 posts a day (`POST_INTERVAL_MIN=144` is 10 a day). Raise it only if engagement holds.
- **Alerts:** the bot messages the admin when the queue is empty, a post fails, the scraper errors, or a backup fails.
- **Admins** must press `/start` on both bots once, or Telegram blocks their messages to them.

## 8. Growth plan

Findings checked in Dec 2026, to be re-verified before spending:

- Telegram Ads bans drugs, alcohol and tobacco, adult and shocking content, and anything of
  dubious legality in every cabinet. If a destination falls in a banned category, rewriting the creative won't help.
- Reseller entry is roughly 250-500 EUR. The self-serve Gram cabinet starts around 20 Gram. Telegram only publishes the minimum CPM.
- Channels can be rejected for basics: no post in two weeks, missing profile image or description, language mismatch.

**Order of work**
1. Weeks 1-4: channel content, simple website, free channels.
   - Short videos (Reels, TikTok).
   - Promoter and club partnerships.
   - QR stickers and flyers in Berlin.
   - Cross-promotion with other Berlin nightlife channels.
2. Month 2: small Telegram Ads test (about 250-500 EUR), nightlife-only message, measure cost per subscriber.
3. Ongoing: SEO (long-tail searches like "techno events Berlin this weekend"), then the mild marketplace teaser once the channel is established.

## 9. Compliance checklist (Germany)

- [ ] Gewerbeanmeldung (business registration), VAT and bookkeeping for all sales.
- [ ] Alcohol: licensing and delivery rules checked. ID check at handover.
- [ ] **Vapes and nicotine: tobacco tax, licensing and advertising rules checked with a lawyer or Zoll BEFORE selling.** Highest legal risk in the plan.
- [ ] Impressum and privacy policy online (privacy policy covers selfie handling and deletion).
- [ ] Selfie step reviewed for GDPR (a face photo used to check identity may count as special-category data). `REQUIRE_SELFIE=false` turns it off.
- [ ] Sales log and cash records.
- [ ] Group rules published and enforced (rule 10).

## 10. Open decisions

| Decision | Status |
|---|---|
| Names for channel, bots, website and domain | Domain: **berlindelivery.shop** (owner's decision, 2026-12-02; note: the name sounds like a shop, so check it against rules 1-2 and ad reviews). Channel and bot names open |
| First scraper sources (events, news, clubs) | Open. User to supply public Telegram channels and Instagram accounts |
| Instagram access (Meta app + own Business account for the Graph API) | Open |
| LLM for captions or plain templates | Plain template for now; LLM optional |
| Posting frequency at launch | 10 a day (`POST_INTERVAL_MIN=144`) |
| Keep the selfie step | Open, pending GDPR check (code supports both) |
| Whether to sell vapes at all | Open, pending legal advice |
| Who the admins and second owner are | Open |
| Where off-server backups are stored | Open (`BACKUP_REMOTE`) |
| Paid VIP tier later | Parked |
| Menu Drop bot drop schedule (15 min, reused from the branch design) | Proposed, to confirm against actual usage once live |
| Ordering bot: offer timeout / backup driver | Proposed: 3 min, 1 backup |
| Ordering bot: location/photo retention window | Proposed: 24 hours |
| Driver account linking (how a driver is tied to a menu) | **Decided (v8): per menu item.** The admin picks the driver (and optional backup) for each menu item at entry time via the Menu Drop bot's `/newmenu` wizard; `/editmenu <id> driver <telegram_id>` changes it later. Only that driver/backup are ever offered orders from that item — never a shared or self-registered pool. |
| Whether gatekeeper being "deactivated" means the systemd service is stopped, or just paused in some other way | Open — could not confirm via VPS (SSH blocked, see below); ask the owner or check once SSH access is restored |

## 11. How to work with this file

- Before any task, read this file, then `CLAUDE.md`.
- If a request conflicts with section 2, stop and ask.
- After finishing a phase, update sections 5 and 6 here.
- Small commits. Propose a plan before large changes.
