<#
  FixThings: one command to start everything.

      .\start.ps1           install if needed, check keys, start, open both screens
      .\start.ps1 -Phone    also open a public HTTPS link so a phone can use the mic

  First start indexes the knowledge base with Gemini, which can take a few minutes.
#>
param([switch]$Phone, [int]$Port = 8080)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# 1. Install on first run
if (-not (Test-Path $py)) {
  Write-Host "Installing (first run only)..." -ForegroundColor Cyan
  py -3.12 -m venv .venv
  & $py -m pip install -q --upgrade pip
  & $py -m pip install -q -e ".[dev]"
}

# 2. Settings
if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
  Write-Host "Created .env. Put GEMINI_API_KEY and TELEGRAM_BOT_TOKEN in it, then run .\start.ps1 again." -ForegroundColor Yellow
  notepad .env
  exit 1
}

# 3. Check the keys against the real services (prints Telegram chat ids)
& $py scripts\check_keys.py

# 4. Open the screens once the server answers, without blocking the server
$base = "http://localhost:$Port"
Start-Job -ScriptBlock {
  param($u)
  for ($i = 0; $i -lt 600; $i++) {
    try { Invoke-WebRequest "$u/healthz" -UseBasicParsing -TimeoutSec 2 | Out-Null; break } catch { Start-Sleep 1 }
  }
  Start-Process "$u/console/"
  Start-Process "$u/"
} -ArgumentList $base | Out-Null

# 5. Optional public HTTPS link for phones (mic needs HTTPS)
if ($Phone) {
  if (Get-Command cloudflared -ErrorAction SilentlyContinue) {
    Write-Host "Phone link: look for the https://...trycloudflare.com address below." -ForegroundColor Cyan
    Start-Process cloudflared -ArgumentList "tunnel", "--url", $base -NoNewWindow
  } else {
    Write-Host "Install cloudflared for a phone link:  winget install Cloudflare.cloudflared" -ForegroundColor Yellow
  }
}

Write-Host ""
Write-Host "Operator screen:     $base/" -ForegroundColor Green
Write-Host "Supervisor console:  $base/console/   (passcode in .env, default 'fixthings')" -ForegroundColor Green
Write-Host "Press Ctrl+C to stop."
Write-Host ""

# 6. Run (indexes the knowledge base automatically on first start)
& $py -m uvicorn app.main:app --port $Port
