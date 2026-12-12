# ShopFloor Voice tasks for Windows PowerShell:  .\tasks.ps1 <task> [-Db path] [-Port 8000] [-HostName 127.0.0.1]
param(
  [string]$Task = "help",
  [string]$Db = "",
  [int]$Port = 8000,
  [string]$HostName = "127.0.0.1"
)
$ErrorActionPreference = "Stop"
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$Var = Join-Path $PSScriptRoot "var"

function Start-Serve([string]$DbPath) {
  New-Item -ItemType Directory -Force -Path $Var | Out-Null
  $script = Join-Path $PSScriptRoot "scripts\serve.ps1"
  $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $script,
    "-Db", $DbPath, "-Port", $Port, "-HostName", $HostName)
  Start-Process -FilePath "powershell.exe" -ArgumentList $argList -WindowStyle Hidden `
    -WorkingDirectory $PSScriptRoot | Out-Null
  "Server starting on http://${HostName}:$Port (db: $DbPath)"
  "Log: $(Join-Path $Var 'server.log')"
  "PID: $(Join-Path $Var 'server.pid')"
}

function Stop-Serve {
  # Stop the supervised server (server.pid) and anything else listening on $Port.
  try {
    $pidFile = Join-Path $Var "server.pid"
    if (Test-Path $pidFile) {
      $old = 0
      [void][int]::TryParse(([string](Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)).Trim(), [ref]$old)
      if ($old -gt 0 -and $old -ne $PID) { Stop-Process -Id $old -Force -ErrorAction SilentlyContinue }
      Remove-Item $pidFile -ErrorAction SilentlyContinue
    }
  } catch { }
  try {
    $owners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
      Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($o in $owners) {
      if ($o -and $o -ne $PID -and $o -ne 0) { Stop-Process -Id $o -Force -ErrorAction SilentlyContinue }
    }
  } catch { }
  Start-Sleep -Milliseconds 500
}
function Wait-Health([int]$Seconds = 45) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
      if ($r.StatusCode -eq 200) { return $true }
    } catch { }
    Start-Sleep -Milliseconds 750
  }
  return $false
}
switch ($Task) {
  "install"    { python -m venv .venv; & $Py -m pip install -r requirements.txt }
  "run"        { & $Py -m uvicorn app.main:app --reload }
  "test"       { & $Py -m pytest -q }
  "lint"       { & $Py -m ruff check app tests scripts }
  "eval"       { & $Py -m app.eval --by-language --out var/eval.json }
  "smoke"      { & $Py scripts/live_smoke.py }
  "live-check" { & $Py scripts/live_call_check.py --lang ta }
  "docker"     { docker compose up --build }
  "reset"      { Stop-Serve; Remove-Item -ErrorAction SilentlyContinue shopfloor.db, var\shopfloor.db, var\demo.db, var\demo.db-wal, var\demo.db-shm }
  "ci"         { & $Py -m ruff check app tests scripts; & $Py -m pytest -q; & $Py -m app.eval --by-language }
  "serve" {
    $target = if ($Db) { $Db } elseif ($env:SHOPFLOOR_DB) { $env:SHOPFLOOR_DB } else { "var/demo.db" }
    # A fresh clone has no database yet: build the plant history once.
    & $Py -m app.demo_seed --db $target --if-missing | Out-Null
    # Keep the phone HTTPS link for QR codes if its tunnel is still running.
    $urlFile = Join-Path $Var "phone_url.txt"
    $tunnel = Get-CimInstance Win32_Process -Filter "Name='cloudflared.exe'" -ErrorAction SilentlyContinue |
      Where-Object { $_.CommandLine -match "127\.0\.0\.1:$Port" }
    if ($tunnel -and (Test-Path $urlFile) -and -not $env:PUBLIC_BASE_URL) {
      $env:PUBLIC_BASE_URL = (Get-Content $urlFile | Select-Object -First 1).Trim()
      "Phone link kept: $($env:PUBLIC_BASE_URL)"
    }
    Stop-Serve
    Start-Serve $target
    return
  }
  "manuals" {
    # Verify the committed maker manuals in data\manuals (re-download any missing),
    # verify each sha256, then check every curated highlight is on its page.
    & $Py -m app.manuals fetch
    if ($LASTEXITCODE -ne 0) { "Some manuals failed; the app still shows steps and page numbers." }
    & $Py -m app.manuals check
    return
  }
  "start" {
    # Fresh clone to running app in one command. No .env needed: without a
    # GEMINI_API_KEY the agent runs offline with the scripted voice.
    # pip and Python write notices to stderr; judge native steps by exit code.
    $ErrorActionPreference = "Continue"
    if (-not (Test-Path $Py)) {
      "Creating .venv and installing requirements (once)..."
      python -m venv .venv
      if ($LASTEXITCODE -ne 0) { throw "python -m venv failed; install Python 3.10+ and retry" }
    }
    & $Py -c "import fastapi, uvicorn, pypdfium2" 2>$null
    if ($LASTEXITCODE -ne 0) {
      "Installing requirements..."
      & $Py -m pip install -q --disable-pip-version-check -r requirements.txt 2>&1 | Out-Host
      if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    }
    New-Item -ItemType Directory -Force -Path $Var | Out-Null
    & $Py -m app.manuals fetch 2>&1 | Out-Null  # no-op when the committed PDFs verify
    Stop-Serve
    & $Py -m app.demo_seed --db var/demo.db --if-missing 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "demo_seed failed (exit $LASTEXITCODE)" }
    $ErrorActionPreference = "Stop"
    Start-Serve "var/demo.db"
    if (-not (Wait-Health 60)) { throw "Server did not report healthy on /health within 60 s. See var\server.log" }
    $mode = if (Test-Path (Join-Path $PSScriptRoot ".env")) { "settings from .env" } else { "no .env: offline scripted voice" }
    "Ready ($mode)"
    "  Operator: http://127.0.0.1:$Port/"
    "  Console:  http://127.0.0.1:$Port/console"
    Start-Process "http://127.0.0.1:$Port/"
    Start-Process "http://127.0.0.1:$Port/console"
    return
  }
  "demo" {
    New-Item -ItemType Directory -Force -Path $Var | Out-Null
    # Manuals are only downloaded once; fetch skips files already verified.
    & $Py -m app.manuals fetch
    Stop-Serve  # release var/demo.db before rebuilding it
    & $Py -m app.demo_seed --db var/demo.db
    if ($LASTEXITCODE -ne 0) { throw "demo_seed failed (exit $LASTEXITCODE)" }
    Start-Serve "var/demo.db"
    if (-not (Wait-Health 45)) { throw "Server did not report healthy on /health within 45 s. See var\server.log" }
    try {
      $ev = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/eval/run" -TimeoutSec 90
      "Eval: saved (see /eval/last)"
    } catch { "Eval: FAILED ($($_.Exception.Message)); continuing" }
    "Preflight: http://127.0.0.1:$Port/health"
    Start-Process "http://127.0.0.1:$Port/"
    Start-Process "http://127.0.0.1:$Port/console"
    return
  }
  "phone" {
    # Public HTTPS link (phone mics need HTTPS). Uses cloudflared from PATH, else
    # var\bin\cloudflared.exe, downloading Cloudflare's signed release if missing.
    New-Item -ItemType Directory -Force -Path $Var | Out-Null
    $cfPath = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
    if (-not $cfPath) {
      $cfPath = Join-Path $Var "bin\cloudflared.exe"
      if (-not (Test-Path $cfPath)) {
        "Downloading cloudflared (about 55 MB, once)..."
        New-Item -ItemType Directory -Force -Path (Split-Path $cfPath) | Out-Null
        curl.exe -sL -o $cfPath --max-time 300 "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
        if ((Get-AuthenticodeSignature $cfPath).Status -ne "Valid") {
          Remove-Item $cfPath -ErrorAction SilentlyContinue
          throw "cloudflared download failed its signature check. Install it with: winget install Cloudflare.cloudflared"
        }
      }
    }
    $cf = @{ Source = $cfPath }
    # Stop a tunnel left over from an earlier run.
    Get-CimInstance Win32_Process -Filter "Name='cloudflared.exe'" -ErrorAction SilentlyContinue |
      Where-Object { $_.CommandLine -match "127\.0\.0\.1:$Port" } |
      ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    $outLog = Join-Path $Var "cloudflared.out.log"
    $errLog = Join-Path $Var "cloudflared.err.log"
    Remove-Item -ErrorAction SilentlyContinue $outLog, $errLog
    $proc = Start-Process -FilePath $cf.Source -ArgumentList @("tunnel", "--url", "http://127.0.0.1:$Port") `
      -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
    $url = $null
    $deadline = (Get-Date).AddSeconds(45)
    while (-not $url -and (Get-Date) -lt $deadline) {
      Start-Sleep -Milliseconds 750
      foreach ($f in @($outLog, $errLog)) {
        if (Test-Path $f) {
          $m = Select-String -Path $f -Pattern 'https://[A-Za-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue |
            Select-Object -First 1
          if ($m) { $url = $m.Matches[0].Value; break }
        }
      }
      if ($proc.HasExited) { break }
    }
    if (-not $url) {
      "No tunnel URL after 45 s (cloudflared exited: $($proc.HasExited)). See $outLog and $errLog."
      exit 1
    }
    Set-Content -Path (Join-Path $Var "phone_url.txt") -Value $url
    # Restart the server with this link as its public address, so every QR code
    # and the phone screen use HTTPS. The process env wins over .env.
    $target = if ($Db) { $Db } else { "var/demo.db" }
    & $Py -m app.demo_seed --db $target --if-missing | Out-Null
    $env:PUBLIC_BASE_URL = $url
    Stop-Serve
    Start-Serve $target | Out-Null
    [void](Wait-Health 45)
    Remove-Item Env:PUBLIC_BASE_URL -ErrorAction SilentlyContinue
    ""
    "  Open on the phone:  $url"
    "  QR sheet:           $url/qr/sheet   (QR codes now point at this link)"
    "  Server db:          $target"
    ""
    "The link works while this laptop and the tunnel run (tunnel PID $($proc.Id))."
    "It changes every time you run this. Stop the tunnel: Stop-Process -Id $($proc.Id)"
    return
  }
  default      { "Tasks: start install run test lint eval smoke live-check docker reset ci serve demo phone manuals" }
}
