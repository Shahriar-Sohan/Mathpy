# MathMentor launcher (F2c-R)
# Starts the loopback FastAPI backend and the Next.js frontend, waits for both,
# validates direct and proxied readiness, and (optionally) opens Edge.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File Launch.ps1
#   powershell -ExecutionPolicy Bypass -File Launch.ps1 -NoBrowser
#   powershell -ExecutionPolicy Bypass -File Launch.ps1 -FrontendPort 3200 -BackendPort 8100
#
# Options:
#   -FrontendPort <int>   Port for the Next.js frontend (default: 3100)
#   -BackendPort  <int>   Port for the FastAPI backend    (default: 8010)
#   -NoBrowser            Do not open a browser window
#   -Build                Force a fresh frontend build even if .next exists
#
# Ports already in use are skipped in favour of the next free loopback port
# (the actual pair is recorded in the exit summary). Loopback only; this
# script never stops or touches processes it did not start.

[CmdletBinding()]
param(
    [int]$FrontendPort = 3100,
    [int]$BackendPort = 8010,
    [switch]$NoBrowser,
    [switch]$Build,
    [int]$ReadySeconds = 120
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSCommandPath
if (-not $Repo) { $Repo = Split-Path -Parent $MyInvocation.MyCommand.Path }
$Scratch = Join-Path $Repo '.scratch'
$Frontend = Join-Path $Repo 'frontend'
$FrontendOutLog = Join-Path $Scratch 'frontend.stdout.log'
$FrontendErrLog = Join-Path $Scratch 'frontend.stderr.log'
$BackendOutLog = Join-Path $Scratch 'backend.stdout.log'
$BackendErrLog = Join-Path $Scratch 'backend.stderr.log'

New-Item -ItemType Directory -Force -Path $Scratch | Out-Null

# --- Port selection (busy -> next free; other services untouched) ---------------
function Test-PortFree {
    param([int]$Port)
    $listener = $null
    try {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($listener) { $listener.Stop() }
    }
}

function Resolve-Port {
    param([int]$Requested, [string]$Role)
    if (Test-PortFree -Port $Requested) {
        Write-Host "$Role port $Requested is free (as requested)"
        return $Requested
    }
    $p = $Requested
    while ($p -lt 65535) {
        $p++
        if (Test-PortFree -Port $p) {
            Write-Host "$Role port $Requested is busy - using $p instead"
            return $p
        }
    }
    throw "No free port available for $Role port starting at $Requested"
}

$FrontendPort = Resolve-Port -Requested $FrontendPort -Role 'Frontend'
$BackendPort = Resolve-Port -Requested $BackendPort -Role 'Backend'
$FrontendOrigin = "http://127.0.0.1:$FrontendPort"
$BackendOrigin = "http://127.0.0.1:$BackendPort"
Write-Host ""
Write-Host "Frontend: $FrontendOrigin"
Write-Host "Backend:  $BackendOrigin"
Write-Host ""

# --- Prerequisites ------------------------------------------------------------
$Python = Join-Path $Repo '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    Write-Host 'Creating project .venv...'
    python -m venv (Join-Path $Repo '.venv')
    $Python = Join-Path $Repo '.venv\Scripts\python.exe'
    & $Python -m pip install -r (Join-Path $Repo 'requirements.txt')
}

$Node = Get-Command node -ErrorAction SilentlyContinue
if (-not $Node) { Write-Error 'node not found on PATH -- install Node.js 18+ and retry.'; exit 1 }
$NextCli = Join-Path $Frontend 'node_modules\next\dist\bin\next'

# --- Frontend deps + production build ------------------------------------------
if (-not (Test-Path $NextCli)) {
    Write-Host 'Installing frontend dependencies...'
    Push-Location $Frontend
    npm install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { Pop-Location; Write-Error 'npm install failed'; exit 1 }
    Pop-Location
}

if ($Build -or -not (Test-Path (Join-Path $Frontend '.next'))) {
    Write-Host 'Building frontend...'
    Push-Location $Frontend
    & $Node.Source $NextCli build
    if ($LASTEXITCODE -ne 0) { Pop-Location; Write-Error 'next build failed'; exit 1 }
    Pop-Location
}

# Clear previous logs from any prior run
foreach ($f in @($FrontendOutLog, $FrontendErrLog, $BackendOutLog, $BackendErrLog)) {
    if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue }
}

# --- Backend ----------------------------------------------------------------------
$env:PYTHONPATH = Join-Path $Repo 'src'
$env:PYTHONUTF8 = '1'
$Backend = Start-Process -FilePath $Python `
    -ArgumentList '-m','uvicorn','mathmentor.api:create_app','--factory','--host','127.0.0.1','--port',$BackendPort `
    -WorkingDirectory $Repo -PassThru -WindowStyle Minimized `
    -RedirectStandardOutput $BackendOutLog -RedirectStandardError $BackendErrLog
Write-Host "Backend PID $($Backend.Id) -- out: $BackendOutLog | err: $BackendErrLog"

# --- Frontend -----------------------------------------------------------------------
$env:MATHMENTOR_BACKEND_ORIGIN = $BackendOrigin
Write-Host "Launching frontend: FilePath=$($Node.Source)  NextCli=$NextCli  Port=$FrontendPort"
try {
    $FrontendProc = Start-Process -FilePath $Node.Source `
        -ArgumentList $NextCli,'start','-p',$FrontendPort `
        -WorkingDirectory $Frontend -PassThru -WindowStyle Minimized `
        -RedirectStandardOutput $FrontendOutLog -RedirectStandardError $FrontendErrLog
    Write-Host "Frontend PID $($FrontendProc.Id) -- out: $FrontendOutLog | err: $FrontendErrLog"
} catch {
    Write-Host "FRONTEND LAUNCH ERROR: $($_.Exception.Message)"
    Write-Host "Next CLI: $NextCli"
    Get-ChildItem -Path $Scratch -ErrorAction SilentlyContinue
    Stop-Children
    exit 1
}

# --- Wait for readiness (direct + proxied) -------------------------------------------
function Test-Http {
    param([string]$Url, [int]$TimeoutSec = 5)
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec $TimeoutSec
        return $r.StatusCode
    } catch {
        if ($_.Exception.Response) { try { return [int]$_.Exception.Response.StatusCode } catch { } }
        return $null
    }
}

function Wait-For {
    param([System.Diagnostics.Process]$Process, [string]$Url, [int]$Seconds, [string]$Name)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if ($Process.HasExited) {
            Write-Warning "$Name exited (code $($Process.ExitCode)) before becoming ready"
            return $false
        }
        $code = Test-Http -Url $Url
        if ($code -and $code -ge 200 -and $code -lt 500) { return $true }
        Start-Sleep -Milliseconds 700
    }
    if ($Process.HasExited) {
        Write-Warning "$Name exited (code $($Process.ExitCode)) while waiting for $Url"
        return $false
    }
    Write-Warning "$Name did not become ready within ${Seconds}s ($Url)"
    return $false
}

function Stop-Children {
    foreach ($p in @($Backend, $FrontendProc)) {
        if ($p -and -not $p.HasExited) {
            Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host ''
Write-Host 'Waiting for backend...'
if (-not (Wait-For -Process $Backend -Url "$BackendOrigin/api/health" -Seconds 60 -Name 'Backend')) {
    Write-Host '--- backend.stdout.log ---'; Get-Content $BackendOutLog -ErrorAction SilentlyContinue | Select-Object -Last 40
    Write-Host '--- backend.stderr.log ---'; Get-Content $BackendErrLog -ErrorAction SilentlyContinue | Select-Object -Last 40
    Stop-Children
    exit 1
}
Write-Host 'Backend is healthy.'

Write-Host 'Waiting for frontend...'
if (-not (Wait-For -Process $FrontendProc -Url $FrontendOrigin -Seconds $ReadySeconds -Name 'Frontend')) {
    Write-Host '--- frontend.stdout.log ---'; Get-Content $FrontendOutLog -ErrorAction SilentlyContinue | Select-Object -Last 40
    Write-Host '--- frontend.stderr.log ---'; Get-Content $FrontendErrLog -ErrorAction SilentlyContinue | Select-Object -Last 40
    Stop-Children
    exit 1
}
Write-Host 'Frontend is up.'

# --- Validate the proxied path through Next -------------------------------------------
Start-Sleep -Milliseconds 500
$proxyCode = Test-Http -Url "$FrontendOrigin/api/health"
if ($proxyCode -ne 200) {
    Write-Warning "Proxy check failed: $FrontendOrigin/api/health returned $([string]$proxyCode)"
    Write-Host '--- frontend.stderr.log ---'; Get-Content $FrontendErrLog -ErrorAction SilentlyContinue | Select-Object -Last 40
    Stop-Children
    exit 1
}
Write-Host 'Proxy check OK: /api/health through the frontend returns 200.'

# --- Open browser ------------------------------------------------------------------------
if (-not $NoBrowser) {
    $Edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
    if (-not (Test-Path $Edge)) { $Edge = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe" }
    if (Test-Path $Edge) {
        Start-Process $Edge $FrontendOrigin
    } else {
        Start-Process $FrontendOrigin
    }
}

Write-Host ''
Write-Host "MathMentor is running at $FrontendOrigin"
Write-Host "Backend PID $($Backend.Id) -- $BackendOrigin"
Write-Host "Frontend PID $($FrontendProc.Id) -- $FrontendOrigin (proxied /api -> $BackendOrigin)"
Write-Host "Browser: $(if ($NoBrowser) {'disabled (-NoBrowser)'} else {'edge'})"
Write-Host 'Stop with: stop-process -Id ' -NoNewline
Write-Host "$($Backend.Id),$($FrontendProc.Id)"
