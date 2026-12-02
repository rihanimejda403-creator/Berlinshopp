# Deploy runbook for Claude Code

Start Claude Code in the repo folder and say:

> Follow deploy/CLAUDE_DEPLOY.md step by step. Stop at every STOP and wait for me.

---

## Rules for Claude (read first)

- Read `PROJECT_TRUTH.md` and `CLAUDE.md` first. They win over this file.
- **Never** read, print, type or store bot tokens or chat IDs. The user types them on the server.
- **Never** type a password or passphrase. If a command needs one, give the user the command to run
  themselves with the `!` prefix (for example `! ssh -t ...`).
- **Never** delete a `known_hosts` entry or accept a new host key until the user has confirmed the
  fingerprint (step 2).
- Use `-o BatchMode=yes -o ConnectTimeout=15` on every `ssh`/`scp` you run yourself, so nothing hangs on a prompt.
- At every **STOP**, explain what the user must do, then wait.
- If a step fails, show the error, explain it and stop. Don't improvise workarounds on the server.

## Values

| Name | Value |
|---|---|
| VPS IP | Not in the repo. On the laptop: `ssh -G berlin-vps \| findstr /b hostname` (or ask the user). Write it as `<VPS_IP>` below |
| Root login key | `~/.ssh/id_ed25519_berlin_vps` |
| Repo URL (server side) | `git@github.com:rihanimejda403-creator/Berlinshopp.git` |
| Repo URL (laptop side) | `git@github.com-rihani:rihanimejda403-creator/Berlinshopp.git` (alias in `~/.ssh/config`) |
| App folder on server | `/opt/berlin-nights` (service user `berlin`) |

Shorthand used below:

```
ROOT = ssh -i ~/.ssh/id_ed25519_berlin_vps -o BatchMode=yes -o ConnectTimeout=15 root@<VPS_IP>
```

---

## Step 1: Code on GitHub

1. `ssh -o BatchMode=yes -T git@github.com-rihani` must greet **rihanimejda403-creator**.
   If it greets another account or fails: **STOP**. The key `~/.ssh/id_ed25519_rihani.pub` must be added
   on GitHub (rihanimejda403-creator → Settings → SSH and GPG keys).
2. `git status`. Commit pending tracked changes in small commits (for example the
   `deploy/vps.ps1` remote-URL fix and this file). Don't commit `.env*` files.
3. `python -m pytest -q`. All tests must pass. If they fail: **STOP**.
4. `git push -u origin main`.
5. `git ls-remote origin` must list `refs/heads/main`.

## Step 2: Server identity (host key)

The laptop has an old host key for this IP in `~/.ssh/known_hosts`, so SSH refuses to connect.

1. **STOP.** Ask the user to open **hPanel → VPS → Browser terminal** and run:
   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```
   and paste the `SHA256:...` value. Expected: `SHA256:V3pkmmCUGG0DmstdkbRJqhvLr4fLKMDQ/6dIOfd77ak`.
2. Only if the user's value matches:
   ```
   ssh-keygen -R <VPS_IP>
   ssh-keyscan -t ed25519 <VPS_IP> | ssh-keygen -lf -
   ```
   The scanned fingerprint must equal the user's value. If it doesn't: **STOP**, don't connect.
   If it does, add it: `ssh-keyscan -t ed25519 <VPS_IP> >> ~/.ssh/known_hosts`.
3. Test: `ROOT "whoami; lsb_release -ds"` must print `root` and `Ubuntu 24.04...`.
   If it says `Permission denied (publickey)`: **STOP**. The public key
   `~/.ssh/id_ed25519_berlin_vps.pub` must be added for root (hPanel → VPS → SSH keys).

## Step 3: Install the app

1. Copy the installer:
   `scp -i ~/.ssh/id_ed25519_berlin_vps -o BatchMode=yes deploy/install.sh root@<VPS_IP>:/root/install.sh`
2. Run it: `ROOT "bash /root/install.sh git@github.com:rihanimejda403-creator/Berlinshopp.git"`
   (root needs no sudo; the script is safe to run again).
3. If it exits with code 2, it printed a **deploy key**. **STOP.** The user adds it on GitHub:
   Berlinshopp → Settings → Deploy keys → Add deploy key, **Allow write access OFF**.
   Then run step 3.2 again.
4. It must end with the "Almost done" message and the server tests passing.

## Step 4: Settings on the server (the user types them)

1. Prepare the files (no secrets involved):
   ```
   ROOT "cd /opt/berlin-nights && sudo -u berlin cp -n .env.example .env && sudo -u berlin cp -n sources.example.toml sources.toml && chmod 600 .env"
   ```
2. **STOP.** The user runs this themselves (the `!` prefix runs it in their terminal):
   ```
   ! ssh -t -i ~/.ssh/id_ed25519_berlin_vps root@<VPS_IP> "sudo -u berlin nano /opt/berlin-nights/.env"
   ```
   Tell them: use the **TEST** bot tokens and test chat IDs (rule 8), keep `DRY_RUN=true`,
   keep `AUTO_APPROVE=false`. Save with Ctrl+O, Enter, Ctrl+X.
3. Check without revealing secrets (prints only these two lines):
   `ROOT "grep -E '^(DRY_RUN|AUTO_APPROVE)=' /opt/berlin-nights/.env"`
   Expected: `DRY_RUN=true` and `AUTO_APPROVE=false`. Otherwise: **STOP** and tell the user.

## Step 5: Start and check

1. **STOP** if any copy of the bots runs on the laptop. Ask the user to stop it first
   (two copies cause "Conflict: terminated by other getUpdates request").
2. `ROOT "systemctl restart berlin-nights-poster berlin-nights-gatekeeper"`
3. Wait about 15 seconds, then:
   `ROOT "systemctl --no-pager --lines=20 status berlin-nights-poster berlin-nights-gatekeeper"`
   Both must be `active (running)`. If not, show
   `ROOT "journalctl -u berlin-nights-poster -u berlin-nights-gatekeeper -n 60 --no-pager"` and stop.
4. `ROOT "sudo -u berlin crontab -l"` must show the scraper and backup lines.
5. Ask the user to send `/start` to both test bots from their admin account (section 7 of PROJECT_TRUTH).

## Step 6: Lock down the server (ask first)

**STOP** and offer these. Do them only after a clear yes:

1. Create a `deploy` user for daily use (this is what `.\deploy\vps.ps1` and `ssh berlin-vps` expect):
   ```
   ROOT "id deploy || adduser --disabled-password --gecos '' deploy; usermod -aG sudo deploy; install -d -m 700 -o deploy -g deploy /home/deploy/.ssh; install -m 600 -o deploy -g deploy /root/.ssh/authorized_keys /home/deploy/.ssh/authorized_keys"
   ```
   The user sets its sudo password themselves:
   `! ssh -t -i ~/.ssh/id_ed25519_berlin_vps root@<VPS_IP> passwd deploy`
2. Test: `ssh -o BatchMode=yes berlin-vps whoami` must print `deploy`.
3. Only after step 6.2 works, turn off password logins and root login
   (AGENT_BRIEF section 4). Write a drop-in instead of editing the main file:
   ```
   ROOT "printf 'PasswordAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/99-berlin.conf && sshd -t && systemctl reload ssh"
   ```
   Then test `ssh -o BatchMode=yes berlin-vps whoami` again **before** ending the session.
   From now on the user deploys with `.\deploy\vps.ps1 deploy` (it asks for the deploy user's
   sudo password, so the user runs it, or Claude gives it with the `!` prefix).
   If locked out: hPanel → VPS → Browser terminal still works.

## Step 7: Record it

Update `PROJECT_TRUTH.md` section 5 (what runs on the VPS, with which bots: test or live) and
section 6 (phase 8 status). Commit with a short message.
