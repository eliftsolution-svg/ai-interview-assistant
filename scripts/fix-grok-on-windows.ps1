#Requires -Version 5.1
<#
.SYNOPSIS
  Fix Grok Super Plus subscription connect for AI Interview Assistant on this Windows PC.

.DESCRIPTION
  1) Adds %USERPROFILE%\.grok\bin to your User PATH (permanent)
  2) Installs Grok CLI if missing (via Git Bash + official installer)
  3) Runs: grok login --oauth  (browser sign-in with your SuperGrok / X account)
  4) Verifies ~/.grok/auth.json has a session token
  5) Optionally pulls the Grok-connect fix branch and launches the app

.EXAMPLE
  # From PowerShell (Run as your normal user — not Admin required):
  Set-ExecutionPolicy -Scope Process Bypass
  .\scripts\fix-grok-on-windows.ps1

.EXAMPLE
  # Skip app update / launch — only fix Grok CLI + login:
  .\scripts\fix-grok-on-windows.ps1 -SkipApp
#>
[CmdletBinding()]
param(
    [switch]$SkipApp,
    [switch]$SkipLogin,
    [string]$RepoDir = ""
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "    OK  $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "    !!  $Message" -ForegroundColor Yellow
}

function Write-Fail([string]$Message) {
    Write-Host "    XX  $Message" -ForegroundColor Red
}

function Get-GrokHome {
    if ($env:GROK_HOME -and (Test-Path $env:GROK_HOME)) {
        return $env:GROK_HOME
    }
    return (Join-Path $env:USERPROFILE ".grok")
}

function Get-GrokBin {
    return (Join-Path (Get-GrokHome) "bin")
}

function Find-GrokExe {
    $cmd = Get-Command grok -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) {
        return $cmd.Source
    }
    foreach ($name in @("grok.exe", "grok.cmd", "grok.bat", "grok")) {
        $candidate = Join-Path (Get-GrokBin) $name
        if (Test-Path $candidate) {
            return $candidate
        }
    }
    return $null
}

function Ensure-UserPathHasGrokBin {
    $bin = Get-GrokBin
    if (-not (Test-Path $bin)) {
        New-Item -ItemType Directory -Path $bin -Force | Out-Null
    }

    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not $userPath) { $userPath = "" }
    $parts = $userPath -split ";" | Where-Object { $_ -and $_.Trim() -ne "" }

    $already = $parts | Where-Object { $_.TrimEnd("\") -ieq $bin.TrimEnd("\") }
    if (-not $already) {
        $newPath = if ($userPath.Trim().Length -eq 0) { $bin } else { "$bin;$userPath" }
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        Write-Ok "Added to User PATH: $bin"
    } else {
        Write-Ok "User PATH already has: $bin"
    }

    # Current process PATH (so this script can call grok immediately)
    if (-not (($env:Path -split ";") | Where-Object { $_.TrimEnd("\") -ieq $bin.TrimEnd("\") })) {
        $env:Path = "$bin;$env:Path"
    }
}

function Find-GitBash {
    $candidates = @(
        (Join-Path $env:ProgramFiles "Git\bin\bash.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Git\bin\bash.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Git\bin\bash.exe")
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    $cmd = Get-Command bash -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -match "Git") { return $cmd.Source }
    return $null
}

function Install-GrokCli {
    $bash = Find-GitBash
    if (-not $bash) {
        Write-Fail "Git for Windows (bash) not found."
        Write-Host "    Install Git from https://gitforwindows.org/ then re-run this script."
        Write-Host "    Or install Grok CLI manually from https://grok.x.ai and re-run."
        throw "Git Bash required to install Grok CLI on Windows."
    }
    Write-Ok "Using Git Bash: $bash"
    Write-Host "    Running official installer (https://x.ai/cli/install.sh) ..."
    & $bash -lc "curl -fsSL https://x.ai/cli/install.sh | bash"
    if ($LASTEXITCODE -ne 0) {
        throw "Grok CLI installer exited with code $LASTEXITCODE"
    }
}

function Test-GrokAuthFile {
    $auth = Join-Path (Get-GrokHome) "auth.json"
    if (-not (Test-Path $auth)) {
        return $false
    }
    try {
        $raw = Get-Content -Raw -Path $auth
        $json = $raw | ConvertFrom-Json
        # Look for any entry with a long "key" / access_token
        foreach ($prop in $json.PSObject.Properties) {
            $val = $prop.Value
            if ($null -eq $val) { continue }
            if ($val -is [string] -and $val.Length -ge 24) {
                if ($prop.Name -match "key|token|api") { return $true }
            }
            if ($val.PSObject) {
                $key = $val.key
                if (-not $key) { $key = $val.access_token }
                if ($key -and [string]$key.Length -ge 24) { return $true }
            }
        }
    } catch {
        return $false
    }
    return $false
}

function Invoke-GrokLogin([string]$GrokExe) {
    Write-Host "    A browser window should open. Sign in with the same SuperGrok / X account you pay for."
    Write-Host "    Do NOT paste an API key."
    & $GrokExe login --oauth
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "grok login exited with code $LASTEXITCODE — if the browser finished, continue anyway."
    }
}

function Resolve-RepoDir {
    if ($RepoDir -and (Test-Path $RepoDir)) {
        return (Resolve-Path $RepoDir).Path
    }
    $here = $PSScriptRoot
    if ($here -and (Test-Path (Join-Path $here "..\run.py"))) {
        return (Resolve-Path (Join-Path $here "..")).Path
    }
    $default = Join-Path $env:USERPROFILE "ai-interview-assistant"
    if (Test-Path (Join-Path $default "run.py")) {
        return $default
    }
    return $null
}

function Update-And-LaunchApp([string]$Root) {
    Push-Location $Root
    try {
        if (Test-Path (Join-Path $Root ".git")) {
            Write-Step "Updating app (Grok connect fix branch)"
            git fetch origin 2>$null
            git checkout cursor/fix-grok-subscription-connect-7678 2>$null
            if ($LASTEXITCODE -ne 0) {
                Write-Warn "Could not checkout fix branch — staying on current branch."
            } else {
                git pull origin cursor/fix-grok-subscription-connect-7678
                Write-Ok "On branch cursor/fix-grok-subscription-connect-7678"
            }
        }

        $venvPython = Join-Path $Root ".venv\Scripts\python.exe"
        if (-not (Test-Path $venvPython)) {
            Write-Step "Creating Python venv"
            python -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw "python -m venv failed. Install Python 3.10+ from python.org" }
        }
        Write-Step "Installing Python deps"
        & $venvPython -m pip install -r (Join-Path $Root "requirements.txt")
        Write-Step "Launching AI Interview Assistant"
        Write-Host "    In the app: Link Subscriptions → Grok should show Connected."
        Write-Host "    Set Active subscription to grok, then test an answer."
        Start-Process -FilePath $venvPython -ArgumentList "run.py" -WorkingDirectory $Root
        Write-Ok "Started run.py"
    } finally {
        Pop-Location
    }
}

# --- main ---
Write-Host ""
Write-Host "AI Interview Assistant — Grok subscription fix (Windows)" -ForegroundColor White
Write-Host "User: $env:USERNAME   Home: $env:USERPROFILE"

Write-Step "Ensure %USERPROFILE%\.grok\bin is on PATH"
Ensure-UserPathHasGrokBin

Write-Step "Locate Grok CLI"
$grok = Find-GrokExe
if (-not $grok) {
    Write-Warn "Grok CLI not found — installing..."
    Install-GrokCli
    Ensure-UserPathHasGrokBin
    $grok = Find-GrokExe
}
if (-not $grok) {
    Write-Fail "Still cannot find grok.exe after install."
    Write-Host "    Close this window, open a NEW PowerShell, and re-run this script."
    exit 1
}
Write-Ok "Grok CLI: $grok"
try {
    & $grok --version 2>$null | ForEach-Object { Write-Host "    $_" }
} catch { }

if (-not $SkipLogin) {
    Write-Step "Sign in (grok login --oauth)"
    if (Test-GrokAuthFile) {
        Write-Ok "Existing auth.json found — still running login so this PC gets a fresh session."
    }
    Invoke-GrokLogin -GrokExe $grok

    Write-Step "Verify session token"
    $deadline = (Get-Date).AddMinutes(2)
    $ok = $false
    while ((Get-Date) -lt $deadline) {
        if (Test-GrokAuthFile) { $ok = $true; break }
        Start-Sleep -Seconds 2
    }
    if ($ok) {
        Write-Ok "Linked: $(Join-Path (Get-GrokHome) 'auth.json')"
    } else {
        Write-Fail "No usable token in auth.json yet."
        Write-Host "    Finish the browser sign-in, then re-run:"
        Write-Host "      & `"$grok`" login --oauth"
        Write-Host "    Or in the app: Link Subscriptions → Connect → Refresh"
        exit 2
    }
} else {
    Write-Warn "Skipped login (-SkipLogin)"
    if (Test-GrokAuthFile) {
        Write-Ok "auth.json present"
    } else {
        Write-Warn "auth.json missing — run without -SkipLogin"
    }
}

if (-not $SkipApp) {
    $root = Resolve-RepoDir
    if ($root) {
        Update-And-LaunchApp -Root $root
    } else {
        Write-Warn "App folder not found. Clone it first, then re-run:"
        Write-Host @"
    git clone https://github.com/eliftsolution-svg/ai-interview-assistant.git
    cd ai-interview-assistant
    git fetch origin
    git checkout cursor/fix-grok-subscription-connect-7678
    .\scripts\fix-grok-on-windows.ps1 -SkipLogin
"@
    }
}

Write-Host ""
Write-Host "Done. Open a NEW terminal if 'grok' is still not recognized in other windows." -ForegroundColor Green
Write-Host ""
