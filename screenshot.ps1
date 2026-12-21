# Делает скриншот(ы) экрана, отправляет в панель агента и печатает markdown.
#
#   powershell -ExecutionPolicy Bypass -File .\screenshot.ps1
#   ... -Session session_xxx -Name shot.png -AllScreens
#
# Результат: файл в media\<session>\<name>.png (в корне проекта) и строка
# ![shot](/<session>/<name>.png), которую можно вставить в ответ.

param(
    [string]$Session,
    [string]$Name = 'img.png',
    [switch]$AllScreens,
    [int]$ScreenIndex = 0
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing

$bounds = if ($AllScreens) {
    [System.Windows.Forms.SystemInformation]::VirtualScreen
} else {
    [System.Windows.Forms.Screen]::AllScreens[$ScreenIndex].Bounds
}

$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
$graphics.Dispose()

$temp = Join-Path $env:TEMP ("shot-" + [guid]::NewGuid().ToString('N') + ".png")
$bitmap.Save($temp, [System.Drawing.Imaging.ImageFormat]::Png)
$bitmap.Dispose()

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$args = @((Join-Path $PSScriptRoot 'send_image.py'), '--file', $temp, '--name', $Name)
if ($Session) { $args += @('--session', $Session) }

& $python @args
$code = $LASTEXITCODE
Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue
exit $code