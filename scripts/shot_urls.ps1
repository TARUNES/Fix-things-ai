# Screenshot specific console URLs with headless Edge into var\tabs\.
#   .\scripts\shot_urls.ps1 -Base http://127.0.0.1:8000 -Shots "name|path?query|1600,1000;name2|..."
param([string]$Base = "http://127.0.0.1:8000", [string]$Shots)
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
          "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw "Microsoft Edge not found" }
$var = Join-Path (Split-Path $PSScriptRoot -Parent) "var"
$out = Join-Path $var "tabs"
New-Item -ItemType Directory -Force $out | Out-Null
foreach ($spec in ($Shots -split ";" | Where-Object { $_.Trim() })) {
  $name, $path, $size = $spec -split '\|'
  $file = Join-Path $out "$name.png"
  Remove-Item $file -ErrorAction SilentlyContinue
  Start-Process $edge -WindowStyle Hidden -ArgumentList "--headless=new", "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader", "--hide-scrollbars", "--user-data-dir=$var\edge-prof",
    "--window-size=$size", "--virtual-time-budget=5000", "--screenshot=$file", "$Base/$path" | Out-Null
  $deadline = (Get-Date).AddSeconds(25)
  while (-not (Test-Path $file) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 400 }
  Start-Sleep 1
  Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
    Where-Object { $_.CommandLine -match 'edge-prof' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  if (Test-Path $file) { "$name.png" } else { "${name}: timeout" }
}
