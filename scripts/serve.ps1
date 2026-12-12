# Supervised server: restarts uvicorn if it exits. Usage: .\scripts\serve.ps1 [-Db path] [-Port 8000] [-HostName 127.0.0.1]
param([string]$Db = "var/demo.db", [int]$Port = 8000, [string]$HostName = "127.0.0.1")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Missing $Py. Run .\tasks.ps1 install first." }
$DbPath = if ([System.IO.Path]::IsPathRooted($Db)) { $Db } else { Join-Path $Root $Db }
$env:SHOPFLOOR_DB = $DbPath
# Lets the app print the laptop's Wi-Fi address on QR codes when shared (0.0.0.0).
$env:SHOPFLOOR_BIND = $HostName
$env:SHOPFLOOR_PORT = "$Port"
$Var = Join-Path $Root "var"
New-Item -ItemType Directory -Force -Path $Var | Out-Null
$Log = Join-Path $Var "server.log"
$PidFile = Join-Path $Var "server.pid"
if (Test-Path $PidFile) {
  $oldPid = 0
  [void][int]::TryParse(([string](Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)).Trim(), [ref]$oldPid)
  if ($oldPid -gt 0 -and $oldPid -ne $PID) {
    $other = Get-Process -Id $oldPid -ErrorAction SilentlyContinue
    if ($other -and $other.ProcessName -match '^(powershell|pwsh)$') { exit 0 }  # another supervisor is running
  }
}
Set-Content -Path $PidFile -Value $PID
function Write-Log([string]$Line) { Add-Content -Path $Log -Value ("{0:s} {1}" -f (Get-Date), $Line) }
Write-Log "serve.ps1 start pid=$PID db=$DbPath host=$HostName port=$Port"
while ($true) {
  $ErrorActionPreference = "Continue"
  & $Py -m uvicorn app.main:app --host $HostName --port $Port 2>&1 |
    ForEach-Object { Add-Content -Path $Log -Value "$_" }
  $code = $LASTEXITCODE
  $ErrorActionPreference = "Stop"
  Write-Log "uvicorn exited code=$code; restarting in 2s"
  Start-Sleep -Seconds 2
}
