# Builds release\FocusAI\FocusAI.exe. Run from anywhere.
param([switch]$BuildOnly)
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

# Whisper base.en (MIT licence), pinned so every build ships the same model.
$model = Join-Path $env:LOCALAPPDATA "FocusAI-build\models\ggml-base.en-q5_1.bin"
if (-not (Test-Path $model)) {
    New-Item -ItemType Directory -Force (Split-Path $model) | Out-Null
    curl.exe -sSL --fail -o $model "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en-q5_1.bin"
    if ($LASTEXITCODE -ne 0) { throw "The speech model could not be downloaded." }
}
if ((Get-FileHash $model -Algorithm SHA256).Hash -ne "4baf70dd0d7c4247ba2b81fafd9c01005ac77c2f9ef064e00dcf195d0e2fdd2f") {
    throw "The speech model is damaged. Delete $model and build again."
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
            --add-data "$model;models" `
            --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 `
            --hidden-import pystray._win32 --log-level WARN
    }
} finally { Pop-Location }
if ($BuildOnly) { Write-Host "Built $work\dist\FocusAI\FocusAI.exe"; exit 0 }
robocopy "$work\dist\FocusAI" $target /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Could not update $target. Quit FocusAI from the tray and try again." }
$global:LASTEXITCODE = 0
Write-Host "Built $root\release\FocusAI\FocusAI.exe"
