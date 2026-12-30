# FocusAI

FocusAI is a private focus tracker for Windows, with an Android app that connects to it. It shows where your time goes on both devices, runs a shared focus timer, and learns your patterns from your own history. Everything is stored on your PC.

## Install

Run `release\FocusAI-Setup.exe` after building it (see below). FocusAI appears in the Start menu. Closing the window keeps it in the system tray; use the tray icon to pause monitoring or quit.

The first time it opens, FocusAI explains itself, asks whether to turn on monitoring, and gives a one minute tour. Settings can show the tour again. Monitoring stays off until you turn it on.

## What it does

- **Today:** your focus, neutral, and distracting time around a 24-hour dial, with the phone on the inner ring.
- **Focus:** 25, 45, or 60 minute sessions, 5 minute breaks, and a full-screen view.
- **Insights:** the last week, your best hours, usual stretches, and an outlook based only on your history.
- **Apps and sites:** choose what counts as focus. Changes apply to past activity too.
- **Phone:** pair an Android phone by scanning a code.
- **Voice check-in:** speech is turned into text on the PC with Whisper.
- **Suggestions:** a Windows notification when a break, or a return to focus, looks useful.

## How it is built

| Part | Technology | Folder |
| --- | --- | --- |
| Desktop app | Rust with Tauri 2, SQLite, whisper.cpp | `src-tauri` |
| Interface | React, TypeScript, Vite, Motion | `frontend` |
| Android app | Kotlin, Jetpack Compose | `mobile` |
| Optional Chrome extension | Manifest V3 | `browser_extension` |

Inside `src-tauri/src`:

- `sensor.rs` reads the app in front and how long the PC has been idle.
- `engine.rs` turns that into activity, sessions, and suggestions, once a second.
- `classify.rs`, `history.rs`, and `coach.rs` hold the rules, the statistics, and the timing of suggestions. They have no side effects, so they are easy to test.
- `db.rs` stores everything. `commands.rs` is what the interface can call.
- `phone.rs` serves the Android app, and `browser.rs` serves the Chrome extension.
- `speech.rs` records and transcribes; `voice.rs` summarises the text.

The interface's data types in `frontend/src/bindings` are generated from the Rust types by `cargo test`. Commit them when they change.

## Build on Windows

You need Windows 10 or 11, [Node.js](https://nodejs.org) 22.18 or newer, [Rust](https://rustup.rs), and the [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with the **Desktop development with C++** workload plus **C++ CMake tools** and **C++ Clang Compiler**.

```powershell
packaging\build_desktop.ps1        # test, then build release\FocusAI-Setup.exe
packaging\build_desktop.ps1 -Dev   # open the app with live reloading
```

The first build downloads the 57 MB speech model. Build files go to `%LOCALAPPDATA%\FocusAI-build`, because OneDrive locks files in the project folder.

Run the checks separately with:

```powershell
cd frontend; npm ci; npm test; npm run lint; npm run build
cd ..\src-tauri; cargo test; cargo clippy --all-targets
cd ..\browser_extension; node --test test_popup.js test_service_worker.js
```

`cargo` needs the CMake and clang paths that the build script sets up.

To try things without touching your own history, set `FOCUSAI_DATA` to an empty folder before starting the app. `FOCUSAI_PHONE_PORT` changes the phone sync port.

## Android app

Build with JDK 17 or newer and the Android SDK:

```powershell
cd mobile
.\gradlew.bat testDebugUnitTest assembleDebug
```

On Windows the APK is written to `%LOCALAPPDATA%\FocusAI-build\android\app\outputs\apk\debug\app-debug.apk`. To connect, open **Phone** in FocusAI on the PC, turn on **Phone connection**, choose **Connect a phone**, and scan the code from the Android app. Both devices must be on the same network, and Windows must treat that network as private.

Phone sync is off by default. It is an HTTPS service on port 5443 that accepts only local addresses. The code holds a single-use secret and the PC's certificate fingerprint, and the phone trusts only that certificate. Disconnecting a phone revokes its access and deletes its synced usage.

## Chrome extension

In Chrome, open `chrome://extensions`, turn on Developer mode, choose **Load unpacked**, and select `browser_extension`. It sends the active tab's domain to FocusAI on this PC. FocusAI uses the domain for the live status only when the page title doesn't say enough. It is not saved.

## Privacy

- Stored in `%LOCALAPPDATA%\FocusAI\focusai.db`: app names, window titles, times, focus sessions, your categories, and synced phone usage.
- FocusAI asks Windows how long ago the PC was last used. It doesn't watch the keyboard or mouse.
- Audio stays in memory and is dropped once it becomes text. The text is not saved.
- Exports are JSON files saved to Downloads. They leave out window titles.
- Activity is deleted after 90 days by default. Settings offers 30, 90, 180, or 365 days, and a button that deletes it all. Focus sessions are kept.

## Troubleshooting

- **The phone can't connect.** Check that both devices are on the same Wi-Fi and that Windows shows the network as private. Allow FocusAI if Windows Firewall asks.
- **The extension can't connect.** FocusAI must be running, and no other program may use port 5000.
- **No notifications.** Check Do not disturb and FocusAI's entry in Windows notification settings.
- **No animations.** FocusAI follows Windows' animation setting. Settings can turn them on anyway.
- **Something else.** Logs are in `%LOCALAPPDATA%\FocusAI\logs`.
