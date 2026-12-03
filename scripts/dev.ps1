<#
.SYNOPSIS
  Start Extensyv locally on Windows: SwarmChat (message bus), the backend API and the frontend.

.EXAMPLE
  .\scripts\dev.ps1            # start everything, leave it running
  .\scripts\dev.ps1 -Demo      # fresh database, start everything, seed the demo, open the browser
  .\scripts\dev.ps1 -Stop      # stop what this script started
  .\scripts\dev.ps1 -NoSwarmChat   # SQLite only, no SwarmChat
  .\scripts\dev.ps1 -Engine stations   # one model call per step: no Docker, no harness, much faster than the full agents
  Docker is optional: without it the agents run without web search (a warning, not an error).
#>
param(
  [switch]$Demo,
  [switch]$Stop,
  [switch]$NoSwarmChat,
  [ValidateSet('', 'stations', 'harness')][string]$Engine = ''   # '' keeps AGENT_ENGINE from backend\.env
)

$ErrorActionPreference = 'Stop'
# One copy at a time. Two runs together stop each other's servers and start a second dev server on the same port.
$once = New-Object System.Threading.Mutex($false, 'Global\ExtensyvDevScript')
try { $mine = $once.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $mine = $true }   # a run that was killed
if (-not $mine) { throw 'Another dev.ps1 is already running (starting or stopping). Wait for it to finish, then run this again.' }
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$swarm = Join-Path $root 'swarmchat'
$data = Join-Path $root '.data'
$logs = Join-Path $data 'logs'
$pids = Join-Path $data 'pids.txt'
$py = Join-Path $backend '.venv\Scripts\python.exe'

function Stop-Tree($id) {
  # cmd /c npm run dev leaves node (vite) behind if only cmd is stopped, and a venv python is a shim for the real one
  # through cmd so that "process not found" (already gone) is not an error under $ErrorActionPreference = 'Stop'
  & cmd.exe /c "taskkill /PID $id /T /F >nul 2>&1"
}
function Test-Ours($id) {
  $p = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue
  if (-not $p -or -not $p.CommandLine) { return $false }
  return ($p.CommandLine -like "*$root*" -or $p.CommandLine -like '*app.main:app*' -or $p.CommandLine -like '*swarmchat serve*' -or $p.CommandLine -like '*npm run dev*')
}
function Stop-All {
  if (Test-Path $pids) {
    Get-Content $pids | ForEach-Object {
      # Windows reuses process ids: only stop a pid that is still one of ours, never whatever has taken its number
      if ($_ -match '^\d+$' -and (Test-Ours ([int]$_))) { Stop-Tree ([int]$_) }
    }
    Remove-Item $pids -Force
    Write-Host 'Stopped.'
  } else { Write-Host 'Nothing to stop.' }
}
# A port still held after Stop-All belongs to an earlier run that lost track of it (a second copy of the dev server makes
# the first one serve 504s and a blank page). Extensyv's own are stopped; anything else is reported, never killed.
function Free-Port($port, $what) {
  $held = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
  foreach ($id in $held) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue
    $cmd = if ($p) { $p.CommandLine } else { '' }
    if ($cmd -and ($cmd -like "*$root*" -or $cmd -like '*app.main:app*' -or $cmd -like '*swarmchat serve*')) {
      Write-Host ("  freeing port {0}: an earlier Extensyv {1} (pid {2}) was still running" -f $port, $what, $id)
      Stop-Tree $id
    } else {
      $name = if ($p) { $p.Name } else { 'unknown' }
      throw "Port $port ($what) is in use by $name (pid $id), which is not Extensyv. Stop it, then run this again."
    }
  }
  if ($held) { Start-Sleep -Milliseconds 800 }
}

function Wait-Url($url, $seconds = 40) {
  $end = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $end) {
    try { if ((Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { return $true } } catch { Start-Sleep -Milliseconds 400 }
  }
  return $false
}

function Start-Bg($name, $file, $arguments, $cwd, $envs = @{}) {
  foreach ($k in $envs.Keys) { Set-Item "env:$k" $envs[$k] }
  $p = Start-Process -FilePath $file -ArgumentList $arguments -WorkingDirectory $cwd -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logs "$name.out.log") -RedirectStandardError (Join-Path $logs "$name.err.log")
  Add-Content $pids $p.Id
  Write-Host ("  started {0} (pid {1})" -f $name, $p.Id)
  return $p
}
function Assert-Alive($proc, $name) {
  # an answer from a port proves somebody is listening, not that the process we just started is
  Start-Sleep -Milliseconds 700
  if ($proc.HasExited) { throw "$name exited right after starting. See $logs\$name.err.log" }
}

if ($Stop) { Stop-All; return }

if (-not (Test-Path $py)) { throw "Backend venv missing. Run .\scripts\setup.ps1 first." }
if (-not (Test-Path (Join-Path $frontend 'node_modules'))) { throw "Frontend dependencies missing. Run .\scripts\setup.ps1 first." }
New-Item -ItemType Directory -Force $logs | Out-Null
Stop-All
Free-Port 8000 'backend'
Free-Port 5173 'frontend'
if (-not $NoSwarmChat) { Free-Port 8484 'SwarmChat' }
if ($Demo) { Get-ChildItem $backend -Filter 'extensyv.db*' | Remove-Item -Force -ErrorAction SilentlyContinue }

Write-Host 'Starting Extensyv...'
if (-not $NoSwarmChat) {
  $sw = Join-Path $data 'swarmchat'
  if ($Demo -and (Test-Path $sw)) { Remove-Item $sw -Recurse -Force }
  New-Item -ItemType Directory -Force $sw | Out-Null
  [void](Start-Bg 'swarmchat' $py "-m swarmchat serve --data `"$sw`" --port 8484" $swarm @{ PYTHONPATH = $swarm; PYTHONIOENCODING = 'utf-8' })
  if (-not (Wait-Url 'http://127.0.0.1:8484/v1/health')) { Write-Warning 'SwarmChat did not come up; continuing with the local bus.' }
  $env:BUS = 'auto'
} else { $env:BUS = 'local' }

# SearXNG: web search for the advocate agents (full-agent engine). Its own container, bound to localhost only.
# Optional: with Docker missing or not running, the agents run without web search. Never fatal.
$dockerUp = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # a stopped daemon writes to stderr, which $ErrorActionPreference='Stop' would turn into an exception
  docker info *> $null
  $dockerUp = ($LASTEXITCODE -eq 0)
  if ($dockerUp) {
    $sx = docker ps -a --filter name=^extensyv-searxng$ --format '{{.Status}}' 2>$null
    if (-not $sx) {
      docker run -d --name extensyv-searxng -p 127.0.0.1:8888:8080 -e SEARXNG_SECRET=extensyv-dev-secret `
        -v "$root\deploy\searxng\settings.yml:/etc/searxng/settings.yml:ro" searxng/searxng:latest | Out-Null
      Write-Host '  started searxng (docker, http://127.0.0.1:8888)'
    } elseif ($sx -notmatch '^Up') { docker start extensyv-searxng | Out-Null; Write-Host '  started searxng' }
  }
  $ErrorActionPreference = $prev
}
if (-not $dockerUp) { Write-Warning 'Docker is not running (or not installed): agents will run without web search.' }
# Development sign-in (one click per seeded person). Never enable it in production: the app refuses to start.
$env:DEV_LOGIN_ENABLED = 'true'
if ($Engine) { $env:AGENT_ENGINE = $Engine }
Push-Location $backend
if ($Demo) { & $py -m app.cli seed-demo } else { & $py -m app.cli seed-demo --people-only }
Pop-Location
$backendProc = Start-Bg 'backend' $py '-m uvicorn app.main:app --port 8000' $backend @{ SWARMCHAT_DATA_DIR = (Join-Path $data 'swarmchat') }
if (-not (Wait-Url 'http://127.0.0.1:8000/health')) { throw "Backend failed to start. See $logs\backend.err.log" }
Assert-Alive $backendProc 'backend'

$frontendProc = Start-Bg 'frontend' 'cmd.exe' '/c npm run dev' $frontend
if (-not (Wait-Url 'http://localhost:5173')) { throw "Frontend failed to start. See $logs\frontend.err.log" }
Assert-Alive $frontendProc 'frontend'
if (Select-String -Path (Join-Path $logs 'frontend.err.log') -Pattern 'already in use' -Quiet) { throw "The front end could not take port 5173. See $logs\frontend.err.log" }

if ($Demo) { Start-Process 'http://localhost:5173/login' }

Write-Host ''
Write-Host 'Extensyv:     http://localhost:5173'
Write-Host 'API docs:   http://127.0.0.1:8000/docs'
if (-not $NoSwarmChat) { Write-Host 'SwarmChat:  http://127.0.0.1:8484/view   (needs the view token in .data\swarmchat\view.token)' }
Write-Host 'Stop with:  .\scripts\dev.ps1 -Stop'
