# Tests FocusAI and builds its Windows installer. Run from anywhere.
#   build_desktop.ps1            test, then build release\FocusAI-Setup.exe
#   build_desktop.ps1 -Dev       open the app with live reloading instead
param([switch]$Dev)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $env:LOCALAPPDATA "FocusAI-build"

function Invoke-Step([scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "Build step failed with exit code $LASTEXITCODE." }
}

# OneDrive locks generated folders, so build outside the project.
$env:CARGO_TARGET_DIR = Join-Path $cache "rust"
$env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"

# The speech library needs CMake and clang from the C++ Build Tools.
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (-not (Test-Path $vswhere)) { throw "Install the Microsoft C++ Build Tools first. See README.md." }
$tools = & $vswhere -latest -products * -property installationPath
$env:PATH = "$tools\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin;$env:PATH"
if (-not $env:LIBCLANG_PATH) { $env:LIBCLANG_PATH = "$tools\VC\Tools\Llvm\x64\bin" }

# Whisper base.en (MIT licence), pinned so every build ships the same model.
$model = Join-Path $cache "models\ggml-base.en-q5_1.bin"
if (-not (Test-Path $model)) {
    New-Item -ItemType Directory -Force (Split-Path $model) | Out-Null
    curl.exe -sSL --fail -o $model "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en-q5_1.bin"
    if ($LASTEXITCODE -ne 0) { throw "The speech model could not be downloaded." }
}
if ((Get-FileHash $model -Algorithm SHA256).Hash -ne "4baf70dd0d7c4247ba2b81fafd9c01005ac77c2f9ef064e00dcf195d0e2fdd2f") {
    throw "The speech model is damaged. Delete $model and build again."
}

# all-MiniLM-L6-v2 (Apache 2.0) tells work talk from chit-chat. Pinned as well.
$conversation = Join-Path $cache "models\conversation"
New-Item -ItemType Directory -Force $conversation | Out-Null
$pinned = [ordered]@{
    "config.json"       = "953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41"
    "tokenizer.json"    = "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"
    "model.safetensors" = "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db"
}
foreach ($name in $pinned.Keys) {
    $file = Join-Path $conversation $name
    if (-not (Test-Path $file)) {
        curl.exe -sSL --fail -o $file "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/$name"
        if ($LASTEXITCODE -ne 0) { throw "The conversation model could not be downloaded." }
    }
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $pinned[$name]) {
        throw "The conversation model is damaged. Delete $conversation and build again."
    }
}
$env:FOCUSAI_CONVERSATION_MODEL = $conversation

$tauri = Join-Path $root "frontend\node_modules\.bin\tauri.cmd"
if (-not (Test-Path $tauri)) { Invoke-Step { npm ci --prefix "$root\frontend" } }
Push-Location $root
try {
    if ($Dev) {
        $env:FOCUSAI_SPEECH_MODEL = $model
        Invoke-Step { & $tauri dev }
        exit 0
    }
    # These also write the types that the window shares with Rust.
    # Cargo reads src-tauri\.cargo\config.toml only when it runs in that folder.
    Push-Location src-tauri
    try {
        Invoke-Step { cargo test --release }
        Invoke-Step { cargo test --release unseen_talk_is_judged -- --ignored }
    } finally { Pop-Location }
    Invoke-Step { npm test --prefix frontend }
    $config = Join-Path $cache "bundle.json"
    $files = @{ $model = "models/ggml-base.en-q5_1.bin" }
    foreach ($name in $pinned.Keys) { $files[(Join-Path $conversation $name)] = "models/conversation/$name" }
    $resources = @{ bundle = @{ resources = $files } } | ConvertTo-Json -Depth 5
    [IO.File]::WriteAllText($config, $resources)
    Invoke-Step { & $tauri build --config $config }
} finally { Pop-Location }

$setup = Get-ChildItem "$env:CARGO_TARGET_DIR\release\bundle\nsis\*-setup.exe" | Sort-Object LastWriteTime | Select-Object -Last 1
New-Item -ItemType Directory -Force "$root\release" | Out-Null
Copy-Item $setup.FullName "$root\release\FocusAI-Setup.exe" -Force
Write-Host "Built $root\release\FocusAI-Setup.exe"
