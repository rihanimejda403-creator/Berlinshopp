# Test checklist (phases 1, 5, 6)

Use test bots, a test channel, a test group and a second Telegram account only (rule 8).
Tick each box. Anything that fails: note what you did and what happened.

## 0. Unit tests
- [ ] `python -m pytest -q` shows 60 passed

## 1. Setup
- [ ] Two test bots from @BotFather; tokens in `.env.test` (never in chat or git)
- [ ] Test channel: poster bot is admin with "Post messages"
- [ ] Test group (private supergroup): gatekeeper bot is admin with "Invite users via link" and "Ban users"
- [ ] `CHANNEL_ID`, `MARKET_CHAT_ID`, `ADMIN_IDS` filled in; `DRY_RUN=true`
- [ ] Admin account pressed `/start` on both bots

## 2. Scraper
- [ ] Add ONE real source to `sources.toml` (`enabled = true`)
- [ ] `python -m berlin_nights.scraper --dry-run` prints sensible summaries with source links
- [ ] `python -m berlin_nights.scraper` queues items; running it again adds 0 (duplicates)
- [ ] A broken source (wrong handle) sends an error alert to the admin

## 3. Poster bot (`python -m berlin_nights.poster`)
- [ ] `/status` shows DRY RUN and the queue counts
- [ ] `/queue` lists items; `/show <id>` looks right; flagged items show a reason
- [ ] `/review` shows one card with Approve / Skip; pressing one shows the next card; an old card's button says "Already decided"
- [ ] `/approve <id>`, then `/dropnow`: post arrives in YOUR DM marked DRY RUN
- [ ] `/digest` sends the daily report; it also arrives by itself at `DIGEST_HOUR`
- [ ] `/dropnow` with an empty queue sends one "queue is empty" alert (not repeated)
- [ ] Set `DRY_RUN=false`, restart, `/dropnow`: post appears in the TEST channel
- [ ] `/add https://example.com Open air on Sunday` is approved; `/add https://example.com/x vodka 5€` is flagged

## 4. Gatekeeper (`python -m berlin_nights.gatekeeper`), using the SECOND account
- [ ] `/start` shows the consent text; "No" saves nothing
- [ ] "I agree": asked for a selfie
- [ ] Sending a file instead of a photo: deleted, asked again
- [ ] Photo: admin gets the copy with Approve/Reject; forwarding/saving it is blocked
- [ ] Approve: the selfie copy AND the applicant's original are deleted; the applicant gets a link
- [ ] The link works once; joining marks them as joined (`/stats`)
- [ ] Opening the same link from a THIRD account fails (member limit 1)
- [ ] `/invite` while in the group says "already in"; after leaving, gives a new link; a second `/invite` hits the cooldown
- [ ] Reject flow (after `/reset <id>`): copies deleted, applicant told "not approved"
- [ ] Two admins pressing at the same time: only one decision counts (if you have two admins)
- [ ] `/ban <id>` removes the account from the group
- [ ] Database check: `sqlite3 data/berlin_nights.db "select * from applications"` has only IDs, statuses and times

## 4b. Menu drops (gatekeeper bot, admin account)
- [ ] `/drop Test menu` gives a preview with Post now / Discard; Post now puts it in the TEST group
- [ ] Photo with caption `/drop Friday menu`: preview shows the photo; it is NOT deleted and no application is created
- [ ] A photo WITHOUT the `/drop` caption is deleted with a hint (selfie rules still apply)
- [ ] Forwarding / saving the drop in the group is blocked (protect_content)
- [ ] `/drop` with explicit or drug wording is refused (rule 10)
- [ ] `/schedule <id> <HH:MM>` a few minutes ahead: posted within a minute of that time; admins get a note
- [ ] `/drops` lists drops with status; `/redrop <id>` makes a new draft from an old one

## 5. Soak test (24-48 h)
- [ ] Scraper on a 30-minute cron, poster at 10/day to the test channel
- [ ] Every post read by hand; nothing breaks rule 1
- [ ] `deploy/backup.sh` makes a `.db.gz` that restores (`deploy/recovery.md` step 3)
