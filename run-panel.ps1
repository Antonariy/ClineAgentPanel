# Запуск панели агента (FastAPI/uvicorn) на 127.0.0.1:8080.
# Используется планировщиком задач и watchdog-скриптом.
$ErrorActionPreference = 'Stop'

$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$logs = Join-Path $root 'logs'
if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Path $logs -Force | Out-Null }
$log = Join-Path $logs 'panel.log'
$errLog = Join-Path $logs 'panel.err.log'

if (-not (Test-Path $python)) {
    throw "не найден интерпретатор venv: $python"
}

$listening = Get-NetTCPConnection -State Listen -LocalPort 8080 -ErrorAction SilentlyContinue
if ($listening) {
    Write-Output 'панель уже слушает 8080'
    exit 0
}

Start-Process -FilePath $python `
    -ArgumentList '-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', '8080', '--log-level', 'info' `
    -WorkingDirectory $root `
    -RedirectStandardOutput $log `
    -RedirectStandardError $errLog `
    -WindowStyle Hidden

Write-Output 'панель запущена'
