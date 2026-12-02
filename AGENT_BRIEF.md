# AGENT BRIEF: Berlin Telegram

Hand-off for the coding agent working in this folder. Read `PROJECT_TRUTH.md` first (it wins
over this file), then `CLAUDE.md`, then this file.

Repo: `git@github.com:rihanimejda403-creator/Berlinshopp.git` (private, branch `main`)
Server: Hostinger VPS KVM 1, Ubuntu 24.04, code in `/opt/berlin-nights`. Website: https://berlindelivery.shop
Full server setup (DNS, install, Telegram, website, chief of staff): **`VPS_SETUP.md`**

---

## 1. What exists

| Part | Command | Work task |
|---|---|---|
| Poster bot | `python -m berlin_nights.poster` | Every `POST_INTERVAL_MIN` it posts the oldest **approved** queue item to the public channel. Every `TEASER_EVERY_N_POSTS` posts it posts the teaser with a "Request access" button that opens the gatekeeper bot. Alerts admins when the queue is empty or a post fails. `DRY_RUN=true` sends posts to the admins instead of the channel. |
| Gatekeeper bot | `python -m berlin_nights.gatekeeper` | Private chat only. `/start` → consent (18+) → selfie → admins get it with Approve/Reject → approved user gets a **single-use invite** (`member_limit=1`, expires in `INVITE_EXPIRE_MIN`). Deletes every selfie copy after the decision. Removes anyone who joins with someone else's link and alerts admins. |
| Scraper | `python -m berlin_nights.scraper [--dry-run]` | Cron, every 30 min. Reads `sources.toml` (RSS, public Telegram channels, Instagram Graph API), checks robots.txt, skips duplicates and items older than `MAX_ITEM_AGE_HOURS`, writes a short summary + source link to the queue. The content filter marks risky items `flagged`. |
| Backup | `deploy/backup.sh` | Cron, daily 03:17. Copies the SQLite DB to `data/backups/` (keeps 14), then to `BACKUP_REMOTE` if set. |

Queue statuses: `pending` (needs /approve) · `flagged` (content filter hit, read it first) ·
`approved` (will post) · `posted` · `skipped` · `failed`.

### Bot commands

Poster bot (admins, private chat):
`/status` · `/review` (cards with Approve / Skip buttons) · `/queue` · `/show <id>` · `/approve <id>` · `/skip <id>` · `/add <url> <text>` · `/dropnow` (posts the next channel item; not a group drop) · `/digest` (daily report now)

Gatekeeper bot: users `/start` · `/invite`.
Admins `/pending` · `/stats` · `/reset <id>` · `/ban <id>` · `/migrate` then `/migrate confirm`
Menu drops for the private group (admins): `/drop <text>` or a photo captioned `/drop <text>` →
preview with **Post now / Discard** · `/schedule <id> <HH:MM>` (Berlin time) · `/drops` · `/redrop <id>`

---

## 2. Values (the `.env` file)

One file per environment: `.env.test` on the laptop, `/opt/berlin-nights/.env` on the server.
Chosen with `BN_ENV_FILE`. **Never commit, print or paste these values anywhere.**

| Key | Value | Where it comes from |
|---|---|---|
| `POSTER_BOT_TOKEN` | `123456:ABC...` | @BotFather, poster bot |
| `GATEKEEPER_BOT_TOKEN` | `654321:XYZ...` | @BotFather, gatekeeper bot |
| `GATEKEEPER_BOT_USERNAME` | `my_gate_bot` (no @) | @BotFather |
| `CHANNEL_ID` | `@channelname` or `-100...` | Section 3.4 |
| `MARKET_CHAT_ID` | `-100...` (must start with -100) | Section 3.4 |
| `ADMIN_IDS` | `11111111,22222222` | Each admin's numeric user ID (3.4) |
| `ADMIN_CHAT_ID` | empty, or `-100...` | Optional private admin group for reviews; empty = each admin's DM |
| `DB_PATH` | `data/berlin_nights.db` | Keep default |
| `DRY_RUN` | `true` | Set `false` only after posts look right |
| `POST_INTERVAL_MIN` | `144` | 144 = 10 posts/day. Start here |
| `AUTO_APPROVE` | `false` | Keep `false` the first week |
| `TEASER_EVERY_N_POSTS` | `0` | 0 = off. Turn on once the channel is established |
| `TEASER_TEXT` | `Members area: request access here.` | Must pass the content filter |
| `CHANNEL_SIGNATURE` | e.g. `Berlin Nights` | Shown under each post |
| `DIGEST_HOUR` | `9` | Daily report to admins at this Berlin hour; `-1` = off |
| `REQUIRE_SELFIE` | `true` | `false` if the GDPR check says drop it |
| `INVITE_EXPIRE_MIN` | `15` | |
| `INVITE_COOLDOWN_MIN` | `10` | Minimum gap between `/invite` links |
| `PRIVACY_URL` | `https://<site>/privacy` | Required before launch (rule 9) |
| `SOURCES_FILE` | `sources.toml` | Copy from `sources.example.toml` |
| `MAX_ITEM_AGE_HOURS` | `72` | |
| `SUMMARY_MAX_CHARS` | `400` | |
| `HTTP_USER_AGENT` | `BerlinNightsBot/1.0 (+https://<site>/contact)` | |
| `INSTAGRAM_GRAPH_TOKEN` | long-lived Meta token | Meta developer app (only for Instagram sources) |
| `INSTAGRAM_BUSINESS_ID` | numeric | Your own IG Business account ID |

Crontab-only value: `BACKUP_REMOTE` (e.g. an rclone remote). Still an open decision.

---

## 3. Telegram setup: how the channel and the group work

```
public CHANNEL  <- poster bot posts (admin: Post messages)
      |  teaser button -> t.me/<gatekeeper>?start=channel
GATEKEEPER BOT (private chat) -> consent -> selfie -> admin decision
      |  single-use invite link
private GROUP (marketplace) <- gatekeeper bot is admin (Invite users, Ban users)
```
The channel and the group are separate chats. A ban on one does not touch the other.
A member who has joined stays in the group after their link expires.

Do this twice: once with **test** bots/chats (`.env.test`), later with the **live** ones.

### 3.1 Create the two bots (@BotFather)
1. `/newbot` → poster bot. `/newbot` → gatekeeper bot. Save both tokens straight into the env file.
2. For both: `/setdescription`, `/setabouttext`, `/setuserpic`. Keep the text clean (rule 1),
   e.g. "Berlin nightlife updates". No products, prices or adult/alcohol/vape words.
3. `/setjoingroups` → poster bot → **Disable** (it only needs the channel).
   Gatekeeper: keep it enabled until it's in the group and the backup group, then **Disable**.

### 3.2 Public channel
1. New Channel → **Public**, pick the @username, add a profile picture and a clean description.
2. Administrators → Add admin → poster bot → only **Post messages** on.
3. `CHANNEL_ID=@username`, or the numeric `-100...` ID.

### 3.3 Private marketplace group
1. New Group → Group type **Private**. The ID must start with `-100` (a supergroup).
   If it doesn't, set "Chat history for new members" to Visible; that upgrades it.
2. Administrators → Add admin → gatekeeper bot → **Invite users via link** and **Ban users** on.
   (Groups have no "Post messages" right; admins can always post, which covers menu drops.)
3. Permissions → **Add users: off** for members (otherwise members can add people around the vetting).
4. **Restrict saving content: on** (blocks forwarding and saving, rule 10).
5. Invite links → revoke the primary link. Only the bot hands out links.
6. Add the second admin as co-owner (section 4 of PROJECT_TRUTH).
7. Create the **backup group** the same way, with the gatekeeper bot as admin, and leave it empty.

### 3.4 Find the IDs
- **Your user ID:** message @userinfobot. Put it in `ADMIN_IDS`.
- **Group or channel ID:** with the bot **not running**, add the bot to the chat (or post in the
  channel), then on your own computer:
  `curl "https://api.telegram.org/bot<TOKEN>/getUpdates"` → look for `"chat":{"id":-100...`.
  Don't paste the output anywhere; it contains the token in your shell history only.
- Every admin presses **/start** on **both** bots once, or the bots can't message them.

---

## 4. VPS setup (Hostinger KVM 1, Ubuntu 24.04)

1. **hPanel:** OS = Ubuntu 24.04 (plain, no panel). Add your **SSH public key** (`id_ed25519.pub`).
2. Log in: `ssh root@<vps-ip>`. Then create a sudo user and turn off password login:
   ```bash
   adduser deploy && usermod -aG sudo deploy
   rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
   # /etc/ssh/sshd_config: PasswordAuthentication no, PermitRootLogin no
   systemctl restart ssh        # test `ssh deploy@<vps-ip>` in a NEW window before closing this one
   ```
3. Copy the installer and run it (from the laptop):
   ```bash
   scp deploy/install.sh deploy@<vps-ip>:~
   ssh deploy@<vps-ip>
   sudo bash install.sh git@github.com:rihanimejda403-creator/Berlinshopp.git
   ```
   The first run prints a **deploy key**. Add it on GitHub: Berlinshopp → Settings → Deploy keys →
   Add, **write access off**. Run the command again.
   It installs packages, creates user `berlin`, clones to `/opt/berlin-nights`, runs the tests,
   installs the two systemd services and the crontab, and turns on the firewall (SSH only).
4. Settings on the server (type the values in; start with **test** values):
   ```bash
   sudo -u berlin cp /opt/berlin-nights/.env.example /opt/berlin-nights/.env
   sudo -u berlin nano /opt/berlin-nights/.env
   sudo chmod 600 /opt/berlin-nights/.env
   sudo -u berlin cp /opt/berlin-nights/sources.example.toml /opt/berlin-nights/sources.toml
   sudo systemctl start berlin-nights-poster berlin-nights-gatekeeper
   ```
5. Check:
   ```bash
   systemctl status berlin-nights-poster berlin-nights-gatekeeper
   journalctl -u berlin-nights-gatekeeper -f
   sudo -u berlin crontab -l
   tail -f /opt/berlin-nights/data/scraper.log
   ```
6. Updates after each `git push`: `sudo bash /opt/berlin-nights/deploy/update.sh`
   (pulls, runs the tests, restarts only if they pass).

Only ONE copy of each bot may run at a time. Stop the laptop copy before starting the
server one (otherwise Telegram returns "Conflict: terminated by other getUpdates request").

---

## 5. Task list for the agent (in order)

| # | Task | Done when |
|---|---|---|
| 1 | Set up the venv, run `python -m pytest -q` | 60 passed |
| 2 | Push to GitHub over SSH (`git push -u origin main`) | Code visible on Berlinshopp |
| 3 | Walk the user through 3.1-3.4 with **test** bots. The user types the tokens into `.env.test` | `.env.test` filled, admins pressed /start |
| 4 | Run both bots locally with `BN_ENV_FILE=.env.test` and go through `TESTING.md` sections 3-4 | All boxes ticked |
| 5 | Add the first real source to `sources.toml`, run `scraper --dry-run`, then for real | Sensible summaries, duplicates = 0 on rerun |
| 6 | VPS setup (section 4) with **test** values | Both services active, cron installed |
| 7 | 24-48 h soak test on the test channel, `DRY_RUN=false` | Every post reviewed by hand, nothing breaks rule 1 |
| 8 | Only after legal pages exist (rule 9): swap the server `.env` to **live** values | User confirms go-live |

## 6. The agent must not
- Commit, print, log or paste tokens, chat IDs or `.env` files (rule 7).
- Add code that stores selfies or their file_ids (rule 4).
- Bypass `content_filter.check` for anything public (rule 1).
- Scrape Instagram HTML or private/closed Telegram groups (rule 6).
- Advertise the marketplace anywhere public (rule 2).
- Skip the test bots and go straight to live (rule 8).
- Push or deploy without the user saying so.
