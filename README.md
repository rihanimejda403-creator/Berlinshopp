# Berlin Nights

**Server setup in one guide: [`VPS_SETUP.md`](VPS_SETUP.md)** (bots, website berlindelivery.shop, chief of staff).

Two Telegram bots and a scraper. Read `PROJECT_TRUTH.md` first; it wins over this file.

| Part | Run | Job |
|---|---|---|
| Poster bot | `python -m berlin_nights.poster` | Posts approved queue items to the public channel |
| Gatekeeper bot | `python -m berlin_nights.gatekeeper` | Consent, selfie, approval, single-use invites |
| Scraper | `python -m berlin_nights.scraper` | Fills the queue from `sources.toml` (cron, every 30 min) |
| Backup | `deploy/backup.sh` | Daily DB copy, plus off-server copy |

## Local setup (phase 1)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env.test           # fill in TEST bot tokens and TEST chat IDs
cp sources.example.toml sources.toml
python -m pytest -q
```

Telegram setup for the test environment:
1. Create two bots with @BotFather (poster, gatekeeper). For the gatekeeper, keep the description clean (rule 1).
2. Test channel: add the poster bot as admin with "Post messages".
3. Test group: make it a private supergroup, then add the gatekeeper bot as admin with "Invite users via link" and "Ban users".
4. Every admin presses `/start` on both bots once.
5. Get chat IDs: forward a message from the chat to @userinfobot, or check the bot's logs.

## Run against the test setup

```bash
export BN_ENV_FILE=.env.test
python -m berlin_nights.scraper --dry-run   # see what would be queued
python -m berlin_nights.scraper             # queue it
python -m berlin_nights.poster              # DRY_RUN=true: posts go to admins
python -m berlin_nights.gatekeeper
```

Poster admin commands: `/status /queue /show <id> /approve <id> /skip <id> /add <url> <text> /dropnow`
Gatekeeper user commands: `/start /invite`. Admin commands: `/pending /stats /reset <id> /ban <id> /migrate`

## Item statuses
`pending` waits for `/approve`. `flagged` hit the content filter (rule 1), so read it before approving.
`approved` will be posted. `posted`, `skipped`, `failed` are final (failed can be re-approved).

## Deploy (phase 8): VPS with Ubuntu 24.04

The server pulls the code from GitHub over SSH with a read-only deploy key.

```bash
# on the VPS, as a sudo user (first time)
curl -fsSLO https://raw.githubusercontent.com/<you>/berlin-nights/main/deploy/install.sh  # public repo only
# private repo: copy deploy/install.sh over with scp instead
sudo bash install.sh git@github.com:<you>/berlin-nights.git
# -> prints a deploy key the first time: add it on GitHub (Settings -> Deploy keys, read-only), run again
```
`install.sh` installs packages, creates the `berlin` user, clones to `/opt/berlin-nights`,
runs the tests, installs both systemd services and the crontab, and enables the firewall.
Then create `/opt/berlin-nights/.env` (start with TEST values) and `sources.toml`, and start the bots:
```bash
sudo systemctl start berlin-nights-poster berlin-nights-gatekeeper
sudo journalctl -u berlin-nights-gatekeeper -f      # live logs
```
Updates after each `git push`: `sudo bash /opt/berlin-nights/deploy/update.sh` (restarts only if
tests pass; if they fail it rolls the code back by itself, so the cron scraper never runs untested code).

### From the laptop (Windows): `deploy/vps.ps1`
```powershell
.\deploy\vps.ps1 setup-ssh -Ip <vps-ip>   # once: SSH key + 'berlin-vps' entry in ~/.ssh/config
.\deploy\vps.ps1 install                  # once: copies install.sh, runs it with this repo's URL
.\deploy\vps.ps1 env                      # edit the server .env IN nano on the server (secrets stay there)
.\deploy\vps.ps1 deploy                   # local tests -> git push -> server update.sh
.\deploy\vps.ps1 status                   # services, last scraper/backup lines, disk
.\deploy\vps.ps1 logs gatekeeper          # live logs (poster | gatekeeper | scraper)
.\deploy\vps.ps1 restart                  # or stop / start
```
If PowerShell blocks the script: `powershell -ExecutionPolicy Bypass -File .\deploy\vps.ps1 <command>`.

Recovery: `deploy/recovery.md`.
