# VPS setup: bots, website and chief of staff on one server

One server (Hostinger KVM 1, Ubuntu 24.04) runs everything:

```
GitHub: git@github.com:rihanimejda403-creator/Berlinshopp.git
          │  (server pulls with a read-only deploy key)
          ▼
VPS /opt/berlin-nights
 ├─ poster bot ─────────► public Telegram channel
 ├─ gatekeeper bot ─────► private group (vetting, invites, menu drops)
 ├─ scraper (cron 30 min), retention + backup (cron daily)
 ├─ site_render.py ─────► renders site/*.html to /var/www/berlin-site (plain files, no server of its own)
 └─ chief of staff (Claude Code) ─► daily report + alerts to you on Telegram

/var/www/berlin-site is then served as HTTPS by the Caddy container that already runs this
OpenMausBot box (openmausbot-caddy-1) — see "Website" below. nginx is NOT what serves the
site on this VPS even though deploy/site.sh still installs it.
```

Work through the steps in order. Every script is safe to run again. Commands in `this style`
run **on the VPS** after `ssh`, unless marked "laptop".

**Never** paste tokens, passwords or your `.env` into a chat (including Claude). Type them on the server.

---

## 0. Before you start

- [ ] VPS ordered, Ubuntu 24.04 (plain, no panel), you know its IP address
- [ ] Your SSH key added in hPanel (VPS → SSH keys). Laptop: `.\deploy\vps.ps1 setup-ssh -Ip <ip>` makes one
- [ ] Domain `berlindelivery.shop` in your account, with access to its DNS settings
- [ ] Repo **private** on GitHub (Settings → General → Danger Zone → Change visibility)
- [ ] A Claude account (Pro/Max) for the chief of staff
- [ ] Telegram: two **test** bots, a test channel, a test group (step 3 shows how)

## 1. Point the domain at the server (do this first, DNS takes time)

hPanel → **Domains** → berlindelivery.shop → **DNS / Nameservers** → DNS records:

| Type | Name | Points to | TTL |
|---|---|---|---|
| A | `@` | your VPS IP | 300 |
| A | `www` | your VPS IP | 300 |

Delete any other `A`/`AAAA`/`CNAME` records for `@` and `www` (for example a parking page).
Check from the laptop: `nslookup berlindelivery.shop` shows your VPS IP.

## 2. Install the app from GitHub

Log in as root the first time (laptop): `ssh root@<ip>`

Download the installer and run it with the git link:

```bash
# private repo: copy the installer from the laptop instead (laptop):
#   scp deploy/install.sh root@<ip>:~
# public repo only:
curl -fsSLO https://raw.githubusercontent.com/rihanimejda403-creator/Berlinshopp/main/deploy/install.sh

sudo bash install.sh git@github.com:rihanimejda403-creator/Berlinshopp.git
```

The first run stops and prints a **deploy key** (`ssh-ed25519 AAAA... berlin-nights-vps-deploy`).
Add it on GitHub: Berlinshopp → **Settings → Deploy keys → Add deploy key**, title `vps`,
**Allow write access: OFF**. Then run the same `sudo bash install.sh ...` line again.

It installs Python, git, the firewall and automatic security updates, creates the `berlin` user,
clones the code to `/opt/berlin-nights`, runs the tests, and installs both bots as services
plus the cron jobs. It ends with "Almost done".

## 3. Connect Telegram (test bots first)

### 3.1 Create the bots, channel and group
Follow `AGENT_BRIEF.md` section 3 (3.1 to 3.3): two bots from @BotFather, a public channel with the
poster bot as admin (Post messages), a private group with the gatekeeper bot as admin
(Invite users + Ban users), "Add users" off for members, "Restrict saving content" on.

### 3.2 Put the tokens on the server
```bash
sudo -u berlin cp -n /opt/berlin-nights/.env.example /opt/berlin-nights/.env
sudo -u berlin cp -n /opt/berlin-nights/sources.example.toml /opt/berlin-nights/sources.toml
sudo chmod 600 /opt/berlin-nights/.env
sudo -u berlin nano /opt/berlin-nights/.env
```
Fill in `POSTER_BOT_TOKEN`, `GATEKEEPER_BOT_TOKEN`, `GATEKEEPER_BOT_USERNAME`. Keep `DRY_RUN=true`
and `AUTO_APPROVE=false`. Save: Ctrl+O, Enter, Ctrl+X.

### 3.3 Find the IDs
1. In Telegram, send `/start` to **both** bots from your own account (every admin does this once).
2. Add the gatekeeper bot to the group, and post anything in the channel.
3. On the server:
   ```bash
   sudo bash /opt/berlin-nights/deploy/tg.sh ids gatekeeper   # your user ID and the group ID
   sudo bash /opt/berlin-nights/deploy/tg.sh ids poster       # the channel ID
   ```
4. Put them in `.env` (`sudo -u berlin nano /opt/berlin-nights/.env`): `ADMIN_IDS` (your user ID,
   more admins comma-separated), `MARKET_CHAT_ID` (`-100...`), `CHANNEL_ID` (`-100...` or `@name`).

### 3.4 Check and start
```bash
sudo bash /opt/berlin-nights/deploy/tg.sh check
```
Every line must be ✅ (⚠️ lines are advice). Each admin gets a short "Setup check" message from both
bots. Fix any ❌ as it says, then start the bots:
```bash
sudo systemctl start berlin-nights-poster berlin-nights-gatekeeper
sudo systemctl status berlin-nights-poster berlin-nights-gatekeeper --no-pager
```
In Telegram: `/status` to the poster bot, `/start` to the gatekeeper bot. Then go through
`TESTING.md` with a second Telegram account.

## 4. Website: berlindelivery.shop

**This box is not a plain nginx+certbot VPS.** It's an OpenMausBot host, and OpenMausBot already
runs its own Docker Caddy container (`openmausbot-caddy-1`) bound to ports 80/443 for its own
pairing UI. Because Caddy already holds those ports, `nginx` can never actually bind them here —
`deploy/site.sh`'s own nginx+certbot install will fail to start nginx (it'll sit in `failed`
state), even though the site itself loads fine, because **Caddy is what actually serves
berlindelivery.shop**, not nginx. This is a one-off manual addition, not something `deploy/site.sh`
sets up:

```
/opt/openmausbot/Caddyfile   (OpenMausBot's own config, outside this repo)
  ...
  berlindelivery.shop, www.berlindelivery.shop {
      encode zstd gzip
      root * /var/www/berlin-site
      file_server
  }
```
Caddy auto-provisions and renews its own Let's Encrypt certificate for that block — no certbot
involved. `/var/www/berlin-site` is bind-mounted read-only into the container.

So the only step that actually matters day to day is **rendering the pages**, not installing
nginx:

```bash
sudo mkdir -p /etc/berlin-nights
sudo nano /etc/berlin-nights/site.env      # first time: copy deploy/site.env.example here, fill in your details
sudo bash /opt/berlin-nights/deploy/site.sh --render    # renders site/*.html -> /var/www/berlin-site only
```
`--render` is safe to run anytime and touches nothing but the files in `/var/www/berlin-site`
(which Caddy is already serving read-only). Running `deploy/site.sh` **without** `--render` will
still try to install/restart nginx and certbot — harmless to the live site (Caddy keeps serving
regardless), but it will report `nginx: failed` and shouldn't be relied on to mean the site is
down; check `curl -sI https://berlindelivery.shop/` instead.

In `site.env` set the channel link, the gatekeeper bot link, the Let's Encrypt e-mail, and the
**Impressum**: your real name, a street address where you can be reached (no P.O. box) and an e-mail.
These stay on the server only.

After rendering, add the privacy link to the bots:
`sudo -u berlin nano /opt/berlin-nights/.env` → `PRIVACY_URL=https://berlindelivery.shop/privacy`,
then `sudo systemctl restart berlin-nights-poster berlin-nights-gatekeeper`.

The privacy page is a **draft**. Have it and the Impressum checked before launch (rule 9).
The certificate renews itself via Caddy, not certbot.

## 5. Chief of staff

```bash
sudo bash /opt/berlin-nights/deploy/cos/install.sh
sudo cos login       # once: open the link, log in to Claude, paste the code, then paste the token
sudo cos report      # first report now: it arrives in Telegram from the poster bot
```
What it does by itself:
- **08:30 Berlin every day:** reads the server (services, errors, scraper, backups, website,
  certificate, updates, security, bot numbers) and sends you a report: 📊 Today · 🟢 Running ·
  ⚠️ Problems · 🙋 Needs you · ➡️ Next, with the exact commands to fix things.
- **Every 15 minutes:** a quick health check. You get a 🚨 message when something breaks and a ✅
  when it recovers. Nothing when all is fine.

It is read-only: it runs as the user `cos`, can't read tokens or the database, and can't
change or restart anything. You decide and run the commands it suggests. To talk to it on the
server: `sudo cos chat`. All commands: `sudo cos`.

The bots also send their own report at 9:00 (`DIGEST_HOUR`). The chief of staff includes those
numbers, so you can turn the bot report off with `DIGEST_HOUR=-1` in `.env`.

## 6. Lock down SSH (once everything works)

Follow `deploy/CLAUDE_DEPLOY.md` step 6: a `deploy` user for daily logins, then no passwords and
no root login. Keep the hPanel **Browser terminal** as the way back in if you lock yourself out.

## 7. Daily use

| What | Command (on the VPS) |
|---|---|
| Deploy new code after a `git push` | `sudo bash /opt/berlin-nights/deploy/update.sh` |
| Bots: status / restart / logs | `sudo systemctl status\|restart berlin-nights-poster berlin-nights-gatekeeper` · `sudo journalctl -u berlin-nights-gatekeeper -n 50` |
| Telegram check | `sudo bash /opt/berlin-nights/deploy/tg.sh check` |
| Edit bot settings | `sudo -u berlin nano /opt/berlin-nights/.env` then restart the bots |
| Edit website details | `sudo nano /etc/berlin-nights/site.env` then `sudo bash /opt/berlin-nights/deploy/site.sh --render` (re-renders the pages only; Caddy serves them, no restart needed) |
| Report now / chat | `sudo cos report` · `sudo cos chat` |
| Go live (after testing and legal pages) | swap test tokens/IDs in `.env` for the live ones, `DRY_RUN=false`, restart, `tg.sh check` |
| Something broke | `deploy/recovery.md` |

From the laptop (Windows), `.\deploy\vps.ps1 deploy|status|logs|restart` does the same over SSH.

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| install.sh exits with code 2 | Add the printed deploy key on GitHub, run again |
| `Conflict: terminated by other getUpdates request` | A second copy of a bot runs (laptop?). Stop it |
| tg.sh check: "can't be reached ... press Start" | That admin opens the bot in Telegram and presses Start |
| site.sh: "DNS doesn't point here yet" | Fix the A records (step 1), wait, run again |
| site.sh: "still the example value" | Fill in your real details in `/etc/berlin-nights/site.env` |
| `systemctl status nginx` shows `failed` | Expected on this box — Caddy already holds ports 80/443 for OpenMausBot, so nginx can't bind them. It isn't what serves berlindelivery.shop; check `curl -sI https://berlindelivery.shop/` instead of nginx's status |
| Site changes not showing after a push | Run `sudo bash /opt/berlin-nights/deploy/site.sh --render` — it only re-renders `/var/www/berlin-site`, which Caddy serves directly. Restarting nginx/certbot does nothing here |
| Report says "Claude couldn't write today's report" | `sudo cos login` again (token expired or missing) |
| No Telegram messages from the chief of staff | Admins pressed /start on the poster bot? `sudo cos check` and `tg.sh check` |
