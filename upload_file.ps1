# Загружает один или несколько файлов в папку сессии и печатает абсолютные ссылки.
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string[]]$File,
    [string]$Session,
    [string[]]$Name
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$script = Join-Path $root 'upload_file.py'
$settingsPath = Join-Path $root 'deploy\settings.json'
if (-not (Test-Path -LiteralPath $script)) {
    throw "не найден загрузчик: $script"
}
$settings = Get-Content -LiteralPath $settingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
$domain = [string]$settings.domain
if ([string]::IsNullOrWhiteSpace($domain)) { throw "не задан domain в $settingsPath" }

$pythonArgs = @($script, '--file') + $File + @('--domain', $domain)
if ($Session) { $pythonArgs += @('--session', $Session) }
foreach ($item in $Name) { $pythonArgs += @('--name', $item) }
& $python @pythonArgs
exit $LASTEXITCODE