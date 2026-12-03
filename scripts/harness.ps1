<#
.SYNOPSIS
  Build the Extensyv fork of DeepSeek Harness (advocate-agent runtime) next to backend\ and frontend\.
.DESCRIPTION
  Clones upstream deepseek-harness at the pinned tag into .\deepseek-harness (unless it exists), applies the fork's
  patches from harness\patches on an `extensyv` branch, then installs and builds. Needs Node ^24.22.3 and pnpm 11.
  The backend finds the build at deepseek-harness\apps\cli\lib\bin.js (HARNESS_ENTRY overrides it).
.EXAMPLE
  .\scripts\harness.ps1            # clone/patch if needed, install, build
  .\scripts\harness.ps1 -Export    # write the fork's commits back to harness\patches
#>
param([switch]$Export)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dir = Join-Path $root 'deepseek-harness'
$patches = Join-Path $root 'harness\patches'
$base = (Get-Content (Join-Path $root 'harness\UPSTREAM') -Raw).Trim()   # e.g. dsh-v0.2.3-alpha.2

if ($Export) {
  Remove-Item (Join-Path $patches '*.patch') -ErrorAction SilentlyContinue
  git -C $dir format-patch "$base..extensyv" -o $patches | Out-Null
  Write-Host "exported: $((Get-ChildItem $patches -Filter *.patch).Name -join ', ')"
  return
}
if (-not (Test-Path $dir)) {
  git clone --branch $base --depth 1 https://github.com/deepseek-ai/deepseek-harness $dir
}
$branch = git -C $dir branch --show-current
if ($branch -ne 'extensyv') {
  git -C $dir switch -c extensyv
  git -C $dir am (Get-ChildItem $patches -Filter *.patch | Sort-Object Name | ForEach-Object FullName)
}
Push-Location $dir
try {
  pnpm install --frozen-lockfile
  pnpm run build
} finally { Pop-Location }
Write-Host "Built: $dir\apps\cli\lib\bin.js. Set AGENT_ENGINE=harness in backend\.env to use it."
