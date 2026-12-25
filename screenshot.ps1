# Делает скриншот(ы) экрана, отправляет в панель агента и печатает markdown.
#
#   powershell -ExecutionPolicy Bypass -File .\screenshot.ps1
#   ... -Session session_xxx -Name shot.png -AllScreens
#   ... -ScreenIndices 0,1 -Name left.png,right.png
#
# Результат: файл в media\<session>\<name>.png (в корне проекта) и строка
# ![shot](https://<domain>/<session>/<name>.png), которую можно вставить в ответ.

param(
    [string]$Session,
    [string[]]$Name,
    [switch]$AllScreens,
    [int]$ScreenIndex = 0,
    [int[]]$ScreenIndices
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$settingsPath = Join-Path $PSScriptRoot 'deploy\settings.json'
$settings = Get-Content -LiteralPath $settingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
$domain = [string]$settings.domain
if ([string]::IsNullOrWhiteSpace($domain)) { throw "не задан domain в $settingsPath" }

$screens = [System.Windows.Forms.Screen]::AllScreens
$indices = if ($AllScreens) { @(-1) }
    elseif ($ScreenIndices -and $ScreenIndices.Count -gt 0) { $ScreenIndices }
    else { @($ScreenIndex) }

if (-not $AllScreens) {
    foreach ($index in $indices) {
        if ($index -lt 0 -or $index -ge $screens.Count) {
            throw "номер экрана вне диапазона: $index (доступно: 0-$($screens.Count - 1))"
        }
    }
}

if ($Name -and $Name.Count -ne 1 -and $Name.Count -ne $indices.Count) {
    throw "укажите одно -Name либо по одному имени на каждый экран ($($indices.Count))"
}

$files = @()
$code = 0
try {
    for ($i = 0; $i -lt $indices.Count; $i++) {
        $index = $indices[$i]
        $bounds = if ($AllScreens) {
            [System.Windows.Forms.SystemInformation]::VirtualScreen
        } else {
            $screens[$index].Bounds
        }

        $bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
        try {
            $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
            try {
                $graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
            } finally {
                $graphics.Dispose()
            }

            $temp = Join-Path $env:TEMP ("shot-" + [guid]::NewGuid().ToString('N') + ".png")
            $bitmap.Save($temp, [System.Drawing.Imaging.ImageFormat]::Png)
            $files += $temp
        } finally {
            $bitmap.Dispose()
        }
    }

    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $sendScript = Join-Path $PSScriptRoot 'send_image.py'
    $sendArgs = @($sendScript, '--file') + $files + @('--domain', $domain)
    if ($Session) { $sendArgs += @('--session', $Session) }
    if ($Name.Count -eq 1 -and $files.Count -gt 1) {
        $Name = @($Name[0]) * $files.Count
    }
    foreach ($fileName in $Name) { $sendArgs += @('--name', $fileName) }

    & $python @sendArgs
    $code = $LASTEXITCODE
} finally {
    foreach ($file in $files) {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
}
exit $code