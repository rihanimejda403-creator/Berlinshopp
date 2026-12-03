# Recovery runbook

## The private group is banned or deleted
1. Create a new private group. Add the Menu Drop bot and the Ordering bot as admins
   (Ordering bot with "Invite users via link").
2. Get the new group's chat ID and set `MARKET_CHAT_ID` in `.env` on the VPS.
3. `sudo systemctl restart berlin-nights-menu-bot berlin-nights-order-bot`
4. Create a join-request invite link for the new group (or tap /start on the Ordering bot to see one is issued).
5. In the Ordering bot, as admin: `/recover https://t.me/+newlink`. It shows how many members will be contacted; confirm.
   Only members who consented through the bot can be reached.
6. Approve the join requests as they arrive.

## A bot is banned
1. Create a new bot with @BotFather, put the new token in `.env`.
2. Add it to the chats with the same admin rights as the old one.
3. Restart that service. The database is untouched, so menus, drivers, members and orders are kept.
4. If it was the Ordering bot, update `ORDER_BOT_USERNAME` too: the Order buttons on NEW posts use it.

## The VPS is lost
1. New VPS, follow `deploy/setup.md`.
2. Restore the newest database backup to `/opt/berlin-nights/data.db` (owner `bots`) before starting the services.

## An admin account is lost
Another admin changes `ADMIN_IDS` in `.env` and restarts the bots. Keep a second owner on the group.
