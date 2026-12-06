<#
  Local developer tasks for Windows PowerShell.  Usage:  .\tasks.ps1 <task>
  Tasks: setup, run, test, lint, ingest, eval, docker
#>
param([Parameter(Position = 0)][string]$Task = "help")
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"

switch ($Task) {
  "setup" {
    if (-not (Test-Path .venv)) { py -3.12 -m venv .venv }
    & $py -m pip install --upgrade pip
    & $py -m pip install -e ".[dev]"
    if (-not (Test-Path .env)) { Copy-Item .env.example .env; "Created .env from .env.example" }
  }
  "run"    { & $py -m uvicorn app.main:app --reload --port 8080 }
  "test"   { & $py -m pytest -q --timeout=25 }
  "lint"   { & $py -m ruff check . }
  "ingest" { & $py -m app.cli ingest }
  "eval"   { & $py -m app.cli eval --out reports/eval.json }
  "docker" {
    docker build -t fixthings .
    docker run --rm -p 8080:8080 -e AUTO_SEED_DEMO=true -e STORE_BACKEND=memory fixthings
  }
  default  { Get-Content $PSCommandPath | Select-Object -First 4 }
}
