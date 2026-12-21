# Watchdog: держит панель и SSH-туннель до сервера.
# Запускать из планировщика задач каждые 5 минут (через deploy\run-hidden.vbs).
# Скрипт идемпотентен: если всё живо — ничего не делает.
# Пути считаются от самого скрипта, адреса берутся из deploy\settings.json.

$ErrorActionPreference = 'Stop'

$deployDir = $PSScriptRoot
$root = Split-Path -Parent $deployDir
$logsDir = Join-Path $root 'logs'
if (-not (Test-Path $logsDir)) { New-Item -ItemType Directory -Path $logsDir -Force | Out-Null }
$log = Join-Path $logsDir 'watchdog.log'

function Note([string]$message) {
    $line = '{0} {1}' -f (Get-Date -Format s), $message
    Add-Content -LiteralPath $log -Value $line -Encoding utf8
}

# --- 0. настройки ----------------------------------------------------------
$settingsPath = Join-Path $deployDir 'settings.json'
if (-not (Test-Path $settingsPath)) {
    Note 'settings: нет deploy\settings.json (скопируйте settings.example.json)'
    exit 1
}
$settings = Get-Content -LiteralPath $settingsPath -Raw -Encoding UTF8 | ConvertFrom-Json

$panelPort = [int]$settings.panelPort
$tunnelListen = '{0}:{1}' -f $settings.tunnelListenHost, $settings.tunnelListenPort
$remote = '{0}:127.0.0.1:{1}' -f $tunnelListen, $panelPort
$sshKey = Join-Path $deployDir 'ssh\id_agent'
$knownHosts = Join-Path $deployDir 'ssh\known_hosts_vds'
$tunnelTarget = '{0}@{1}' -f $settings.tunnelUser, $settings.vpsHost

# --- 1. защита от наложения запусков ---------------------------------------
$lockPath = Join-Path $logsDir 'watchdog.lock'
if (Test-Path $lockPath) {
    $age = (Get-Date) - (Get-Item $lockPath).LastWriteTime
    if ($age.TotalMinutes -lt 4) {
        exit 0
    }
}
New-Item -ItemType File -Path $lockPath -Force | Out-Null

# --- 2. панель на 127.0.0.1:<panelPort> -------------------------------------
$panelUp = [bool](Get-NetTCPConnection -State Listen -LocalPort $panelPort -ErrorAction SilentlyContinue)
if (-not $panelUp) {
    try {
        & (Join-Path $root 'run-panel.ps1') | Out-Null
        Note 'panel: started'
    } catch {
        Note "panel: start failed: $($_.Exception.Message)"
    }
}
# --- 3. SSH reverse-туннель tunnelListen -> 127.0.0.1:<panelPort> ----------
$tunnelArgs = @(
    '-N', '-T',
    '-o', 'BatchMode=yes',
    '-o', 'ConnectTimeout=10',
    '-o', 'ExitOnForwardFailure=yes',
    '-o', 'ServerAliveInterval=30',
    '-o', 'ServerAliveCountMax=3',
    '-o', 'TCPKeepAlive=yes',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-o', "UserKnownHostsFile=$knownHosts",
    '-i', $sshKey,
    '-R', $remote,
    $tunnelTarget
)

$tunnel = Get-CimInstance Win32_Process -Filter "Name='ssh.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match [regex]::Escape($remote) }

if (-not $tunnel) {
    try {
        Start-Process -FilePath "$env:WINDIR\System32\OpenSSH\ssh.exe" `
            -ArgumentList $tunnelArgs -WindowStyle Hidden
        Note "tunnel: restarted ($remote -> $tunnelTarget)"
    } catch {
        Note "tunnel: start failed: $($_.Exception.Message)"
    }
}

# --- 4. ротация разросшихся логов ------------------------------------------
foreach ($name in @('panel.log', 'panel.err.log')) {
    $path = Join-Path $logsDir $name
    if (Test-Path $path) {
        $size = (Get-Item $path).Length
        if ($size -gt 20MB) {
            Move-Item -LiteralPath $path -Destination "$path.1" -Force
            Note "log rotated: $name ($size bytes)"
        }
    }
}

# --- 5. уборка старых вложений панели --------------------------------------
# Панель складывает приложенные к сообщениям файлы в %TEMP%\agent-panel-attach
# по подкаталогу на сессию; старше суток они не нужны.
$attachRoot = Join-Path $env:TEMP 'agent-panel-attach'
if (Test-Path $attachRoot) {
    Get-ChildItem -LiteralPath $attachRoot -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-1) } |
        ForEach-Object {
            Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
            Note "attach cleaned: $($_.Name)"
        }
}

Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
