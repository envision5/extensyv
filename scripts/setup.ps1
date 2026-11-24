<#
.SYNOPSIS
  First-time setup on Windows: backend venv + dependencies, frontend dependencies, backend/.env.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

Write-Host '== backend'
Push-Location (Join-Path $root 'backend')
if (-not (Test-Path '.venv')) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --quiet -e '.[dev]'
if (-not (Test-Path '.env')) { Copy-Item '.env.example' '.env'; Write-Host 'created backend\.env (LLM_PROVIDER=mock; edit it to use a real model)' }
Pop-Location

Write-Host '== frontend'
Push-Location (Join-Path $root 'frontend')
npm install --no-fund --no-audit
Pop-Location

if (-not (Test-Path (Join-Path $root 'swarmchat\swarmchat\server.py'))) {
  Write-Warning 'swarmchat\ not found. Clone it next to backend\ and frontend\ (or run with -NoSwarmChat).'
}
Write-Host 'Done. Next: .\scripts\dev.ps1 -Demo'
