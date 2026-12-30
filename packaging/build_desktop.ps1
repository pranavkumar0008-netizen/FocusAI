# Builds release\FocusAI\FocusAI.exe. Run from anywhere.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root "backend\venv\Scripts\python.exe"
$work = Join-Path $root "packaging\build"
New-Item -ItemType Directory -Force $work | Out-Null

function Invoke-Step([scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "Build step failed with exit code $LASTEXITCODE." }
}

Push-Location (Join-Path $root "frontend")
try { Invoke-Step { npm run build } } finally { Pop-Location }

Push-Location (Join-Path $root "backend")
try {
    Invoke-Step { & $python -c "import sys, desktop; desktop.tray_image().resize((256, 256)).save(sys.argv[1], sizes=[(16,16),(32,32),(48,48),(256,256)])" "$work\FocusAI.ico" }
    Invoke-Step {
        & $python -m PyInstaller desktop.py --name FocusAI --windowed --noconfirm --clean `
            --icon "$work\FocusAI.ico" --distpath "$root\release" --workpath $work --specpath $work `
            --add-data "$root\frontend\dist;frontend\dist" `
            --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 `
            --hidden-import pystray._win32 --log-level WARN
    }
} finally { Pop-Location }
Write-Host "Built $root\release\FocusAI\FocusAI.exe"
