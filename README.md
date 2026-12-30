# FocusAI

FocusAI is a private focus tracker for Windows, with an Android app that connects to it. It gives each PC a focus score that says plainly whether the person there is on track or distracted, and it shows why. Everything is stored on that PC.

## Install

Run `release\FocusAI-Setup.exe` after building it (see below). FocusAI appears in the Start menu. Closing the window keeps it in the system tray; use the tray icon to pause monitoring or quit.

The first time it opens, FocusAI explains itself, asks whether to turn on monitoring, and gives a one minute tour. Settings can show the tour again. Monitoring stays off until you turn it on.

## What it does

- **Today:** a focus score from 0 to 100 with one verdict: on track (70 or more), drifting (40 to 69), or distracted. Below it is what the time went on.
- **Focus:** 25, 45, or 60 minute sessions judged by apps, by apps and conversation, or by conversation alone. Each finished session keeps its score.
- **Coach:** a separate agent that reads apps, conversations and sessions together, sums up today or the last 7 days, compares it with before, and gives up to three pieces of advice with the reason for each.
- **Insights:** the last week, your best hours, usual stretches, and an outlook based only on your history.
- **Apps and sites:** choose what counts as focus. Changes apply to past activity too.
- **Phone:** pair an Android phone by scanning a code. The PC then shows whether you were on your phone, what for, and how much of it was while you were using the PC.
- **Suggestions:** a Windows notification when a break, or a return to focus, looks useful.

## On the phone

The Android app keeps its own focus score for the phone, and works without a PC. Mail, calendars, documents and work chat count as focus. Games, videos and social media are distracting. Anything else, such as WhatsApp or a browser, is neutral until you decide, because the app can't see what happens inside another app. Tap an app to change what it counts as.

Once connected, the phone sends app names and times to the PC, and both follow the same categories. **My PC** in the app shows the PC's score and the coach, and starts any of the three kinds of session.

## The focus score

The score is the share of time spent on focus. Neutral time counts half and distracting time counts nothing, so sort any unknown work apps in **Apps & sites** to make it fair.

In a voice session the microphone is on until the session ends. Whisper turns speech into words, and a small language model judges whether they are about work or chit-chat. Chit-chat counts as distracted, and work talk counts as focus unless a distracting app is in front. Talk that isn't clearly either changes nothing. A result appears up to about half a minute after people speak.

With a phone connected, its apps also count towards the PC's score, but only while a focus session is running: mail on the phone is work, and social media is a distraction. Breaks and evenings are never counted, and conversation-only sessions leave the phone out. Android sends phone use about every 15 minutes when the app is closed, so a finished session's score can still drop a little later.

It understands English only, it makes mistakes, and it can't tell who is speaking, so treat the score as a prompt for a conversation rather than proof. Tell everyone near the microphone before using it: recording conversations at work without consent is against the law in many places.

To teach it your team's vocabulary, add sentences to `src-tauri/src/conversation_examples.txt` and build again.

## How it is built

| Part | Technology | Folder |
| --- | --- | --- |
| Desktop app | Rust with Tauri 2, SQLite, whisper.cpp, Candle | `src-tauri` |
| Interface | React, TypeScript, Vite, Motion | `frontend` |
| Android app | Kotlin, Jetpack Compose | `mobile` |
| Optional Chrome extension | Manifest V3 | `browser_extension` |

Inside `src-tauri/src`:

- `sensor.rs` reads the app in front and how long the PC has been idle.
- `engine.rs` turns that into activity, sessions, and suggestions, once a second.
- `classify.rs`, `history.rs`, and `coach.rs` hold the rules, the statistics, and the timing of suggestions. They have no side effects, so they are easy to test.
- `agent.rs` is the coach. It works everything out from the records with fixed rules, so it costs nothing, needs no internet, and can't make things up. It sees how long conversations were about work or chit-chat, not what was said.
- `db.rs` stores everything. `commands.rs` is what the interface can call.
- `phone.rs` serves the Android app, and `browser.rs` serves the Chrome extension.
- `speech.rs` listens during voice sessions, and `conversation.rs` judges what was said.

The interface's data types in `frontend/src/bindings` are generated from the Rust types by `cargo test`. Commit them when they change.

## Build on Windows

You need Windows 10 or 11, [Node.js](https://nodejs.org) 22.18 or newer, [Rust](https://rustup.rs), and the [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with the **Desktop development with C++** workload plus **C++ CMake tools** and **C++ Clang Compiler**.

```powershell
packaging\build_desktop.ps1        # test, then build release\FocusAI-Setup.exe
packaging\build_desktop.ps1 -Dev   # open the app with live reloading
```

The first build downloads two models, 57 MB for speech and 91 MB for judging conversations. Build files go to `%LOCALAPPDATA%\FocusAI-build`, because OneDrive locks files in the project folder.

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

On Windows the APK is written to `%LOCALAPPDATA%\FocusAI-build\android\app\outputs\apk\debug\app-debug.apk`. The tests also draw the app's screens; set `FOCUSAI_SHOTS` to a folder to keep the pictures.

To test the connection itself, run `cargo test serves_the_android_test -- --ignored` in `src-tauri` with `FOCUSAI_TEST_PAIRING_FILE` set to a new file and `FOCUSAI_TEST_WAV` to any 16 kHz mono recording. Within three minutes, run the Android tests with `FOCUSAI_TEST_PAIRING` set to that file's contents.

To connect, open **Phone** in FocusAI on the PC, turn on **Phone connection**, choose **Connect a phone**, and scan the code from the Android app. Both devices must be on the same network, and Windows must treat that network as private.

Phone sync is off by default. It is an HTTPS service on port 5443 that accepts only local addresses. The code holds a single-use secret and the PC's certificate fingerprint, and the phone trusts only that certificate. Disconnecting a phone revokes its access and deletes its synced usage.

## Chrome extension

In Chrome, open `chrome://extensions`, turn on Developer mode, choose **Load unpacked**, and select `browser_extension`. It sends the active tab's domain to FocusAI on this PC. FocusAI uses the domain for the live status only when the page title doesn't say enough. It is not saved.

## Privacy

- Stored in `%LOCALAPPDATA%\FocusAI\focusai.db`: app names, window titles, times, focus sessions, what conversations counted as, your categories, and synced phone usage.
- FocusAI asks Windows how long ago the PC was last used. It doesn't watch the keyboard or mouse.
- The microphone is on only during a voice session. When a phone starts one, the PC shows a notification. Audio and words stay in memory on this PC and are dropped once judged. Only the times, and whether the talk was work, chit-chat, or unclear, are saved.
- Exports are JSON files saved to Downloads. They leave out window titles.
- Activity is deleted after 90 days by default. Settings offers 30, 90, 180, or 365 days, and a button that deletes it all. Focus sessions are kept.

## Troubleshooting

- **The phone can't connect.** Check that both devices are on the same Wi-Fi and that Windows shows the network as private. Allow FocusAI if Windows Firewall asks.
- **No phone activity appears.** Usage access is off on the phone. Open FocusAI there and follow its steps. If Android shows the switch in grey, open App info for FocusAI, tap the three dots, choose **Allow restricted settings**, and try again.
- **The extension can't connect.** FocusAI must be running, and no other program may use port 5000.
- **No notifications.** Check Do not disturb and FocusAI's entry in Windows notification settings.
- **No animations.** FocusAI follows Windows' animation setting. Settings can turn them on anyway.
- **Something else.** Logs are in `%LOCALAPPDATA%\FocusAI\logs`.
