<#
Laptop -> VPS control for Berlin Nights (Windows PowerShell 5.1+).
Run from the repo folder:  .\deploy\vps.ps1 <command> [options]

  setup-ssh -Ip <vps-ip> [-User deploy]
                 One time. Makes an SSH key for the VPS (if missing) and adds the
                 'berlin-vps' entry to ~/.ssh/config. Paste the printed public key
                 into hPanel (SSH keys) before the first login.
  install        One time. Copies install.sh to the VPS and runs it with this repo's
                 GitHub URL. The first run prints a deploy key for GitHub.
  env            Opens the server's .env in nano ON THE SERVER. You type the values
                 there; tokens never pass through this laptop or git (rule 7).
  deploy         Local tests -> git push -> server pulls, tests, restarts the bots
                 (rolls back by itself if the server tests fail).
  status         Both services + the last scraper / backup log lines.
  logs [poster|gatekeeper|scraper]   Live logs (Ctrl+C to stop).
  restart | stop | start             Both bots.
  shell          Plain SSH session.

Only ONE copy of each bot may run. Stop the laptop copy before starting the server.
#>
param(
    [Parameter(Position = 0)][string]$Command = "help",
    [Parameter(Position = 1)][string]$Target = "",
    [string]$Ip = "",
    [string]$User = "deploy",
    [string]$HostAlias = "berlin-vps"
)
$ErrorActionPreference = "Stop"
$App = "/opt/berlin-nights"
$Services = "berlin-nights-poster berlin-nights-gatekeeper"
$Root = Split-Path -Parent $PSScriptRoot

function Invoke-Remote([string]$cmd) {
    # -t gives sudo a terminal so it can ask for the deploy user's password
    ssh -t -o ConnectTimeout=15 $HostAlias $cmd
    if ($LASTEXITCODE -eq 255) {
        throw "Can't reach '$HostAlias' over SSH. Run .\deploy\vps.ps1 setup-ssh -Ip <vps-ip>, add the key in hPanel, then test: ssh $HostAlias"
    }
    if ($LASTEXITCODE -ne 0) { throw "Remote command failed (exit $LASTEXITCODE)." }
}

function Assert-Ssh {
    if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
        throw "ssh not found. Windows: Settings -> Apps -> Optional features -> OpenSSH Client."
    }
}

switch ($Command) {
    "setup-ssh" {
        if (-not $Ip) { throw "Usage: .\deploy\vps.ps1 setup-ssh -Ip <vps-ip> [-User deploy]" }
        $sshDir = Join-Path $HOME ".ssh"
        $key = Join-Path $sshDir "id_ed25519_berlin_vps"
        if (-not (Test-Path $sshDir)) { New-Item -ItemType Directory $sshDir | Out-Null }
        if (-not (Test-Path $key)) {
            Write-Host "Creating SSH key $key (choose a passphrase when asked)"
            ssh-keygen -t ed25519 -C "berlin-vps" -f $key
        }
        $config = Join-Path $sshDir "config"
        $existing = if (Test-Path $config) { Get-Content $config -Raw } else { "" }
        if ($existing -match "(?m)^Host\s+$([regex]::Escape($HostAlias))\s*$") {
            Write-Host "~/.ssh/config already has 'Host $HostAlias'. Edit it by hand to change the IP."
        } else {
            $block = "`r`nHost $HostAlias`r`n    HostName $Ip`r`n    User $User`r`n    IdentityFile ~/.ssh/id_ed25519_berlin_vps`r`n    IdentitiesOnly yes`r`n    ServerAliveInterval 30`r`n"
            Add-Content -Path $config -Value $block -Encoding ascii
            Write-Host "Added 'Host $HostAlias' ($User@$Ip) to $config"
        }
        Write-Host "`nPublic key (safe to share). Add it in hPanel -> VPS -> SSH keys:`n"
        Get-Content "$key.pub"
        Write-Host "`nFirst login is as root until the '$User' user exists: ssh -i $key root@$Ip  (AGENT_BRIEF section 4, step 2)"
    }
    "install" {
        Assert-Ssh
        $repo = (git -C $Root remote get-url origin).Trim()
        # The laptop may use an ~/.ssh/config alias (git@github.com-xyz:...); the server only knows github.com
        $repo = $repo -replace '^git@github\.com-[^:]+:', 'git@github.com:'
        scp (Join-Path $Root "deploy/install.sh") "${HostAlias}:~/install.sh"
        if ($LASTEXITCODE -ne 0) { throw "scp failed" }
        Invoke-Remote "sudo bash ~/install.sh $repo"
    }
    "env" {
        Assert-Ssh
        Invoke-Remote "sudo -u berlin bash -c 'cd $App && [ -f .env ] || cp .env.example .env; [ -f sources.toml ] || cp sources.example.toml sources.toml; chmod 600 .env' && sudo -u berlin nano $App/.env"
        Write-Host "Saved on the server. Apply with: .\deploy\vps.ps1 restart"
    }
    "deploy" {
        Push-Location $Root
        try {
            $branch = (git rev-parse --abbrev-ref HEAD).Trim()
            if ($branch -ne "main") { throw "On branch '$branch'. The server follows 'main'." }
            $dirty = git status --porcelain --untracked-files=no
            if ($dirty) { throw "Uncommitted changes. Commit them first:`n$dirty" }
            $py = Join-Path $Root ".venv\Scripts\python.exe"
            if (-not (Test-Path $py)) { $py = "python" }
            Write-Host "==> Local tests"
            & $py -m pytest -q
            if ($LASTEXITCODE -ne 0) { throw "Local tests failed. Nothing pushed." }
            Write-Host "==> git push origin main"
            git push origin main
            if ($LASTEXITCODE -ne 0) { throw "git push failed." }
        } finally { Pop-Location }
        Assert-Ssh
        Write-Host "==> Server update"
        Invoke-Remote "sudo bash $App/deploy/update.sh"
    }
    "status" {
        Assert-Ssh
        Invoke-Remote "systemctl --no-pager --lines=5 status $Services; echo; echo '--- scraper.log'; tail -n 5 $App/data/scraper.log 2>/dev/null; echo '--- backup.log'; tail -n 3 $App/data/backup.log 2>/dev/null; echo; df -h / | tail -1"
    }
    "logs" {
        Assert-Ssh
        switch ($Target) {
            "scraper"    { Invoke-Remote "tail -n 50 -f $App/data/scraper.log" }
            "poster"     { Invoke-Remote "sudo journalctl -u berlin-nights-poster -n 50 -f" }
            "gatekeeper" { Invoke-Remote "sudo journalctl -u berlin-nights-gatekeeper -n 50 -f" }
            default      { Invoke-Remote "sudo journalctl -u berlin-nights-poster -u berlin-nights-gatekeeper -n 50 -f" }
        }
    }
    { $_ -in "restart", "stop", "start" } {
        Assert-Ssh
        Invoke-Remote "sudo systemctl $Command $Services && systemctl --no-pager --lines=0 status $Services"
    }
    "shell" { ssh $HostAlias }
    default {
        Get-Content $PSCommandPath | Select-Object -Skip 1 -First 22 | ForEach-Object { $_ }
    }
}
