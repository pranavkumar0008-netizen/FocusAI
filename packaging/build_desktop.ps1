# Builds release\FocusAI\FocusAI.exe. Run from anywhere.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root "backend\venv\Scripts\python.exe"
# OneDrive locks generated folders, so build outside the project and copy the result in.
$work = Join-Path $env:LOCALAPPDATA "FocusAI-build\desktop"
$target = Join-Path $root "release\FocusAI"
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
            --icon "$work\FocusAI.ico" --distpath "$work\dist" --workpath $work --specpath $work `
            --add-data "$root\frontend\dist;frontend\dist" `
            --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 `
            --hidden-import pystray._win32 --log-level WARN
    }
} finally { Pop-Location }
robocopy "$work\dist\FocusAI" $target /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Could not update $target. Quit FocusAI from the tray and try again." }
$global:LASTEXITCODE = 0
Write-Host "Built $root\release\FocusAI\FocusAI.exe"
