# Deploy to the VPS (Ubuntu 24.04)

Do this only after the test run on test bots and test chats has passed (see README).

1. Create a user and put the code in place
   ```bash
   sudo adduser --disabled-password --gecos "" bots
   sudo mkdir -p /opt/berlin-nights && sudo chown bots:bots /opt/berlin-nights
   sudo -u bots git clone <your private repo> /opt/berlin-nights
   cd /opt/berlin-nights
   sudo -u bots python3 -m venv venv
   sudo -u bots ./venv/bin/pip install -r requirements.txt
   ```
2. Settings: `sudo -u bots cp .env.example .env`, fill in the LIVE tokens and chat IDs, `chmod 600 .env`.
3. Services
   ```bash
   sudo cp deploy/berlin-nights-*.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now berlin-nights-poster-bot berlin-nights-menu-bot berlin-nights-order-bot
   journalctl -u berlin-nights-order-bot -f      # watch the logs
   ```
4. Scraper: `sudo cp deploy/scraper.cron /etc/cron.d/berlin-nights-scraper`
5. Backups: add the cron line from `deploy/backup.sh` and set `BACKUP_TARGET`.
6. Firewall: `ufw allow OpenSSH && ufw enable`. The bots only make outgoing connections, no open ports needed.

Update later: `git pull`, then `sudo systemctl restart berlin-nights-*`.
