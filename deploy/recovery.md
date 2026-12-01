# Recovery runbook

Keep this short and current. Practise steps 2 and 3 once on the test setup.

## Before anything goes wrong
- Second admin is co-owner of the marketplace group and the channel (section 4).
- Backup group exists, is empty, and the gatekeeper bot is an admin in it with
  "Invite users" and "Ban users" rights. Write its chat ID here: `BACKUP_MARKET_CHAT_ID = ...`
- `BACKUP_REMOTE` is set and the last off-server backup is less than 24 h old.

## 1. Gatekeeper bot or group not responding
```
sudo systemctl status berlin-nights-gatekeeper
sudo journalctl -u berlin-nights-gatekeeper -n 100
sudo systemctl restart berlin-nights-gatekeeper
```

## 2. Marketplace group lost (deleted, or the owner account lost)
Use this for account loss, mistakes, or a takedown you believe was wrong.
If Telegram removed the group for breaking its rules, don't just recreate it:
fix the cause first, because recreating can get the owners and the bot banned.

1. In `/opt/berlin-nights/.env` set `MARKET_CHAT_ID` to the backup group's ID.
2. `sudo systemctl restart berlin-nights-gatekeeper`
3. In a private chat with the gatekeeper bot: `/migrate`, check the group ID and
   count it shows, then `/migrate confirm`.
4. Members who had blocked the bot are counted as "blocked". They come back with `/start` then `/invite`.
5. Create a new empty backup group and update the ID above.

## 3. Restore the database
```
sudo systemctl stop berlin-nights-poster berlin-nights-gatekeeper
cp data/berlin_nights.db data/berlin_nights.db.broken
gunzip -c data/backups/berlin_nights-YYYYMMDD-HHMM.db.gz > data/berlin_nights.db
sudo systemctl start berlin-nights-poster berlin-nights-gatekeeper
```
If the server is gone: new VPS (README "Deploy"), copy the latest backup from
`BACKUP_REMOTE`, restore as above.

## 4. Public channel restricted
The poster bot and channel are separate from the group (section 3). Members
are not affected. Check the last posts with `/queue` and the content filter,
fix the cause, and don't post until it is understood.

## 5. Leaked invite link
The gatekeeper removes anyone who joins with someone else's link and alerts the admins.
Confirm, then `/ban <link owner id>` (rule 10).
