<#
.SYNOPSIS
  Start InterviewAI locally: Ollama (local language models), the API and the web app, each in its own window.

.EXAMPLE
  .\scripts\start-local.ps1
  .\scripts\start-local.ps1 -PullModels   # first run: download qwen3:4b and gemma3:4b (about 5.5 GB)
  .\scripts\start-local.ps1 -DryRun       # show what would run

.NOTES
  Ollama is found on PATH or at E:\ollama\bin\ollama.exe (override with $env:OLLAMA_EXE).
  Models are stored in $env:OLLAMA_MODELS, or E:\ollama\models if that folder exists.
  Ollama listens on 127.0.0.1 only: it has no authentication, so it must not be exposed.
#>
param([switch]$PullModels, [switch]$DryRun)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

function Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }
function Start-Window($title, $command, $workdir) {
    if ($DryRun) { Write-Host "    [$title] $command  (in $workdir)"; return }
    Start-Process powershell -WorkingDirectory $workdir -ArgumentList '-NoExit', '-Command', "`$Host.UI.RawUI.WindowTitle = '$title'; $command"
}

# Settings the API will use (from .env, if set there).
$envFile = Join-Path $root '.env'
$config = @{}
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*)\s*$') { $config[$Matches[1]] = $Matches[2] }
    }
}
$mainModel = if ($config.OLLAMA_MAIN_MODEL) { $config.OLLAMA_MAIN_MODEL } else { 'qwen3:4b' }
$lightModel = if ($config.OLLAMA_LIGHT_MODEL) { $config.OLLAMA_LIGHT_MODEL } else { 'gemma3:4b' }

if (-not (Test-Path $python)) { throw "Python environment not found at $python. See README: Run without Docker." }

# 1. Ollama
Step 'Local language models (Ollama)'
$ollama = if ($env:OLLAMA_EXE) { $env:OLLAMA_EXE } elseif (Get-Command ollama -ErrorAction SilentlyContinue) { (Get-Command ollama).Source } elseif (Test-Path 'E:\ollama\bin\ollama.exe') { 'E:\ollama\bin\ollama.exe' } else { $null }
$running = $false
try { Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 | Out-Null; $running = $true } catch { }
if ($running) {
    Write-Host '    Ollama is already running.'
} elseif (-not $ollama) {
    Write-Host '    Ollama not found: the app will use its fallbacks (trained models and rules). Install it from https://ollama.com' -ForegroundColor Yellow
} else {
    $models = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } elseif (Test-Path 'E:\ollama\models') { 'E:\ollama\models' } else { '' }
    $prefix = "`$env:OLLAMA_HOST = '127.0.0.1:11434';" + $(if ($models) { " `$env:OLLAMA_MODELS = '$models';" } else { '' })
    Start-Window 'InterviewAI - Ollama' "$prefix & '$ollama' serve" $root
    if (-not $DryRun) {
        foreach ($i in 1..30) {
            Start-Sleep -Milliseconds 500
            try { Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 | Out-Null; $running = $true; break } catch { }
        }
        if (-not $running) { Write-Host '    Ollama did not start; check its window.' -ForegroundColor Yellow }
    }
}
if ($running -and $ollama) {
    $installed = (Invoke-RestMethod 'http://127.0.0.1:11434/api/tags').models.name
    foreach ($model in @($mainModel, $lightModel)) {
        $present = $installed -contains $model -or $installed -contains "$model`:latest"
        if ($present) { Write-Host "    $model installed." }
        elseif ($PullModels) {
            Write-Host "    Downloading $model..."
            if (-not $DryRun) { $env:OLLAMA_HOST = '127.0.0.1:11434'; & $ollama pull $model }
        } else {
            Write-Host "    $model is not installed. Run again with -PullModels to download it." -ForegroundColor Yellow
        }
    }
}

# Processes listening on a port, including sockets whose owner has exited while a child still holds them
# (uvicorn --reload on Windows), which Get-NetTCPConnection does not list.
function Get-PortOwners($port) {
    netstat -ano | Select-String "^\s*TCP\s+\S+:$port\s+\S+\s+LISTENING\s+(\d+)" | ForEach-Object { [int]$_.Matches[0].Groups[1].Value } | Sort-Object -Unique
}

# Links in verification and reset emails start with PUBLIC_APP_URL; warn when it is not this web app.
$envFile = Join-Path $root '.env'
$publicUrl = if (Test-Path $envFile) { (Select-String -Path $envFile -Pattern '^\s*PUBLIC_APP_URL\s*=\s*"?([^"#\s]+)' | Select-Object -Last 1).Matches.Groups[1].Value }
if ($publicUrl -and $publicUrl -notmatch '^https?://(localhost|127\.0\.0\.1):5173/?$') {
    Write-Host "    Note: PUBLIC_APP_URL is $publicUrl, so links in emails open that address, not this web app" -ForegroundColor Yellow
    Write-Host '    (http://localhost:5173). Change it in .env if emails should work with this local start.' -ForegroundColor Yellow
}

# 2. API
Step 'API (http://127.0.0.1:8000)'
# An API left running would keep serving the old .env settings: Windows lets a second server listen on the same
# port, and requests can reach either. Stop it, and its worker processes, so this start uses the current settings.
$owners = @(Get-PortOwners 8000)
if ($owners) {
    $old = @(Get-CimInstance Win32_Process | Where-Object { $owners -contains $_.ProcessId -or $owners -contains $_.ParentProcessId })
    $parents = @($old | ForEach-Object { $_.ParentProcessId })
    $old += @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*uvicorn app.main:app*' -and ($parents -contains $_.ProcessId) })
    $old += @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*WindowTitle = 'InterviewAI - API'*" })  # its window
    if ($DryRun) { Write-Host "    stop the API already running (process $($owners -join ', '))" }
    else {
        foreach ($p in $old) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 800
        if (Get-PortOwners 8000) { throw 'Port 8000 is still in use. Close the old "InterviewAI - API" window, then run this again.' }
        Write-Host "    Stopped the API that was already running, so the current .env settings apply."
    }
}
if ($DryRun) { Write-Host '    python scripts\migrate.py (apply database migrations)' } else { & $python (Join-Path $root 'scripts\migrate.py') | Out-Host }
Start-Window 'InterviewAI - API' "& '$python' -m uvicorn app.main:app --app-dir backend --reload --port 8000" $root

# 3. Web app
Step 'Web app (http://localhost:5173)'
$frontend = Join-Path $root 'frontend'
if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    if ($DryRun) { Write-Host '    npm ci (first run)' } else { Push-Location $frontend; npm ci; Pop-Location }
}
if (Get-PortOwners 5173) { Write-Host '    The web app is already running; it reloads changes by itself.' }
else { Start-Window 'InterviewAI - Web' 'npm run dev' $frontend }

Step 'Started. Open http://localhost:5173 (Settings > AI engine shows which models are active).'
