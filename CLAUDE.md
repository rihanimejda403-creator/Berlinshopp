# Instructions for Claude Code

1. Read `PROJECT_TRUTH.md` before any task. It wins over every other file. Then `AGENT_BRIEF.md`.
   For the daily routine and status reports, follow `CHIEF_OF_STAFF.md`.
2. If a request conflicts with its section 2 (hard rules), stop and ask.
3. Never put tokens or chat IDs in code. They belong in `.env.*` files, which git ignores.
4. Never add code that saves a selfie (no download, no file_id in the DB, no logging of it).
5. Anything that reaches the public channel goes through `content_filter.check`. Never bypass it automatically.
6. Scrapers: RSS or official APIs first. Check robots.txt (`sources.base.Robots`). Store a short
   summary plus a link back, never full articles or media. No HTML scraping of Instagram.
7. Run `python -m pytest -q` after every change. New logic gets a test.
8. After finishing a phase, update sections 5 and 6 of `PROJECT_TRUTH.md`.
9. Small commits. Propose a plan before large changes.

Layout: `berlin_nights/` (config, db, textutil, content_filter, captions, access,
poster, gatekeeper, drops, digest, scraper, backup, sources/), `tests/`, `deploy/`.
