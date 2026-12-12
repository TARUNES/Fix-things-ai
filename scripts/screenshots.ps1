# Capture operator and console screenshots with headless Edge into var/.
#   .\scripts\screenshots.ps1 [-Base http://127.0.0.1:8000] [-AllTabs]
#   -AllTabs also captures every console screen at 1366x768 and 1600x1000.
param([string]$Base = "http://127.0.0.1:8000", [switch]$AllTabs)
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
          "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw "Microsoft Edge not found" }
$out = Join-Path (Split-Path $PSScriptRoot -Parent) "var"
New-Item -ItemType Directory -Force $out | Out-Null
$jobs = @(
  @{ name = "shot_operator"; size = "500,900"; url = "$Base/" },
  @{ name = "shot_operator_wide"; size = "1600,1000"; url = "$Base/" },
  @{ name = "shot_console"; size = "1600,1000"; url = "$Base/console?nostream" }
)
if ($AllTabs) {
  $tabs = "overview", "live", "floor", "calls", "safety", "approvals", "alerts", "gaps", "stock", "docs", "eval", "start"
  foreach ($t in $tabs) {
    foreach ($s in "1366,768", "1600,1000") {
      $jobs += @{ name = "tab_${t}_$($s -replace ',', 'x')"; size = $s; url = "$Base/console?nostream&tab=$t" }
    }
  }
}
if ($AllTabs) { New-Item -ItemType Directory -Force (Join-Path $out "tabs") | Out-Null }
foreach ($j in $jobs) {
  $dir = if ($j.name -like "tab_*") { Join-Path $out "tabs" } else { $out }
  $file = Join-Path $dir "$($j.name).png"
  Remove-Item $file -ErrorAction SilentlyContinue
  Start-Process $edge -WindowStyle Hidden -ArgumentList "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--hide-scrollbars",
    "--user-data-dir=$out\edge-prof", "--window-size=$($j.size)", "--virtual-time-budget=4000",
    "--screenshot=$file", $j.url | Out-Null
  $deadline = (Get-Date).AddSeconds(25)
  while (-not (Test-Path $file) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 400 }
  Start-Sleep 1
  Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
    Where-Object { $_.CommandLine -match 'edge-prof' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  if (Test-Path $file) { "$($j.name).png" } else { "$($j.name): timeout" }
}
