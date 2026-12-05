# Builds AppHub.exe next to this script, using the Python environment that has pywebview and PyInstaller.
param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$work = Join-Path $env:TEMP 'AppHub-build'
if (-not $Python) {
  $Python = Join-Path $root '.venv\Scripts\python.exe'
  if (-not (Test-Path -LiteralPath $Python)) { python -m venv (Join-Path $root '.venv') }
  & $Python -m pip install -q -r (Join-Path $root 'requirements.txt') pyinstaller==6.22.3
  if ($LASTEXITCODE -ne 0) { throw 'dependency install failed' }
}

$iconCode = @'
import sys
from PIL import Image, ImageDraw
size = 256
im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
mask = Image.new("L", (size, size), 0)
ImageDraw.Draw(mask).rounded_rectangle((8, 8, 248, 248), 56, fill=255)
art = Image.new("RGBA", (size, size), (36, 34, 30, 255))
ImageDraw.Draw(art).polygon([(0, 0), (size, 0), (0, size)], fill=(200, 89, 31, 255))
im.paste(art, (0, 0), mask)
im.save(sys.argv[1], sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
'@
$iconScript = Join-Path $env:TEMP 'apphub_icon.py'
Set-Content -LiteralPath $iconScript -Value $iconCode -Encoding UTF8
& $Python -I $iconScript (Join-Path $root 'apphub.ico')
if ($LASTEXITCODE -ne 0) { throw 'icon generation failed' }

& $Python -m PyInstaller --noconfirm --clean --onefile --windowed --name AppHub `
  --icon (Join-Path $root 'apphub.ico') `
  --add-data "$(Join-Path $root 'web');web" `
  --add-data "$(Join-Path $root 'catalog.json');." `
  --add-data "$(Join-Path $root 'apphub.ico');." `
  --paths $root `
  --distpath $root --workpath (Join-Path $work 'build') --specpath $work `
  (Join-Path $root 'app.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
Get-Item (Join-Path $root 'AppHub.exe') | Select-Object Name, Length, LastWriteTime
