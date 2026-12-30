# FocusAI

FocusAI is a local-first productivity assistant for Windows. When monitoring is enabled, it observes the foreground application and uses activity history to explain focus patterns. It also supports user-controlled focus and break sessions, optional voice context, and an optional Chrome extension for active-tab domain context.

## Features

- Windows foreground activity monitoring, paused by default.
- Focus scoring, explanations, historical patterns, predictions, and optional interventions.
- Focus and break sessions with persisted measurements when available.
- Optional, user-enabled voice analysis and Chrome active-tab context.
- Local retention and deletion controls, plus JSON data export.

## Desktop app

Run `packaging\build_desktop.ps1` to build `release\FocusAI\FocusAI.exe`. Closing the window keeps FocusAI in the system tray; use the tray icon to pause monitoring or quit.

Voice check-ins in the desktop app use a bundled Whisper model (base.en, MIT licence, via whisper.cpp). Audio stays in memory on the PC and is dropped once it becomes text. The first build downloads the 57 MB model. Without the desktop packages, the Voice page falls back to the browser's speech service.

## Android app

The app in `mobile` shows phone usage, controls the shared focus timer, and syncs with the PC over the local network. Build it with JDK 17 or newer and the Android SDK:

```powershell
cd mobile
.\gradlew.bat testDebugUnitTest assembleDebug
```

On Windows the APK is written to `%LOCALAPPDATA%\FocusAI-build\android\app\outputs\apk\debug\app-debug.apk`, outside OneDrive so syncing cannot lock the build. To connect, open **Phone** in FocusAI on the PC, turn on **Phone connection**, choose **Connect a phone**, and scan the code from the Android app. Both devices must be on the same network.

Phone sync is off by default. It uses a separate HTTPS service on port 5443 that accepts only local addresses. The QR code contains a single-use code and the PC's certificate fingerprint, and the phone trusts only that certificate. Disconnecting a phone revokes its access and deletes its synced usage.

## Technology

- Python and Flask backend with local SQLite persistence.
- React and Vite frontend.
- Optional Chrome Manifest V3 extension.

The normal development experience is a local web app: Flask serves the API on loopback port 5000, while Vite serves the dashboard on loopback port 5173. Open the Vite URL in a browser; no desktop wrapper is required.

## Requirements

- Windows 10/11 for foreground monitoring and Windows notifications.
- Python 3.10 or newer; Python 3.11+ is recommended. Windows installs `pywin32` from the backend requirements.
- Node.js 20.19+ or 22.12+ and npm (Vite 8 requirement).
- VS Code is optional. Chrome is required only for the optional extension; any modern browser can view the dashboard.

## First-time setup

1. Open this folder in VS Code using **File > Open Folder**.
2. From the project root, create the backend environment and install dependencies:

   ```powershell
   py -3 -m venv backend\venv
   backend\venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```

   If the environment already exists, skip the `venv` command and run only the install command.
3. Install the frontend's locked dependencies:

   ```powershell
   cd frontend
   npm ci
   cd ..
   ```

4. Start both local services:

   ```powershell
   .\start_focusai.bat
   ```

   This opens separate backend and frontend terminal windows. Keep both open. Or run the backend and frontend commands below in two terminals.
5. Open **http://127.0.0.1:5173** in Chrome, Edge, or another modern browser.

No environment variables are required for normal use. `FOCUSAI_DATABASE_PATH` can intentionally select another SQLite file. Flask debug is off by default; debug mode requires explicit development opt-in.

## Daily startup

After closing the terminals or restarting Windows, run `start_focusai.bat` from the project folder and open **http://127.0.0.1:5173**. Keep both terminals open while using FocusAI. Close them or press **Ctrl+C** in each terminal to stop the development servers.

The Flask API/status URL is **http://127.0.0.1:5000**; the dashboard URL is **http://127.0.0.1:5173**. If Vite reports that port 5173 is occupied, it stops instead of switching ports. Check whether a prior Vite process is still running, then close that process or resolve the conflict before retrying. The backend binds to `127.0.0.1:5000` and does not select a different port.

For a local production-style check, first run `npm run build` inside `frontend`, then start Flask from `backend` with `..\backend\venv\Scripts\python.exe main.py`; the built frontend is served by Flask at **http://127.0.0.1:5000**. API paths remain relative. During development, Vite proxies `/api` to Flask.

## Monitoring

Monitoring is paused by default for a fresh database. In **Settings**, use **Resume Monitoring** to enable observations and **Pause Monitoring** to stop them. An imported database's saved preference is preserved. Paused monitoring is distinct from a backend failure, and unavailable or stale observations should not be read as a zero focus score.

To confirm Flask is running, open **http://127.0.0.1:5000/api/status**. A successful response reports the backend status as online. The Vite page may still load while Flask is unavailable, but API-backed dashboard information will not be current.

## Data and privacy

The default SQLite database is stored at `%LOCALAPPDATA%\FocusAI\focusai.db`; `FOCUSAI_DATABASE_PATH` overrides it. The backend has guarded logic for selecting/copying a legacy database if the default is absent. Do not delete or replace database files as a startup workaround. Back up your database before manually moving it.

In **Settings**, **Export My Data** downloads the documented stored activity and focus/break session records as JSON. The export includes synced phone usage and excludes window titles, voice transcripts/audio, browser context, transient recommendation state, and database details. Missing session measurements remain unavailable. Activity retention defaults to 90 days and supports 30, 90, 180, or 365 days; cleanup applies to closed automatic activity records, while focus-session records are retained. **Delete activity history** removes automatic PC and phone activity records and preserves user-controlled session history.

Browser context is optional and requires enabling the Chrome extension; the extension sends active-tab context to the local backend for normalization. Voice analysis is optional. The desktop app recognises speech on the PC; in a browser without the desktop packages it follows that browser's speech-recognition and permission behavior. Transcript text is analysed only after the user chooses **Check what I said** and is not persisted by FocusAI. FocusAI does not collect raw keystrokes, save audio, or collect full browsing history.

## Troubleshooting

### Python or `py` is not recognized

Install Python for Windows and enable the Python launcher or add Python to `PATH`, then reopen the terminal. If `py` is unavailable but `python` works, use `python -m venv backend\venv` instead.

### Node.js or npm is not recognized

Install a supported Node.js version (20.19+ or 22.12+) with npm, reopen the terminal, then check `node --version` and `npm --version`.

### Python or frontend packages are missing

From the project root, run `backend\venv\Scripts\python.exe -m pip install -r backend\requirements.txt`. From `frontend`, run `npm ci`. These commands install declared dependencies; they do not reset the database.

### Port 5000 or 5173 is occupied

Check whether another FocusAI terminal is still open. Otherwise identify the process using the port and close it before restarting. Flask stays on 5000; Vite stays on 5173 and will report a clear error rather than silently changing ports.

### Dashboard says FocusAI is unavailable

Confirm both terminal windows are running. Open **http://127.0.0.1:5000/api/status**. If it fails, inspect the backend terminal for startup errors. If status works, reload **http://127.0.0.1:5173** and inspect the Vite terminal. Do not mistake paused monitoring for an offline backend.

### Monitoring is paused or current activity is unavailable

Check monitoring status in **Settings** and resume it if desired. After resuming, wait for a fresh foreground observation. Stale or unavailable activity is not presented as a live focus assessment.

### Database initialization fails

Check that the database folder is writable and the database is not held by another process. Read the backend terminal error. Do not delete, reset, replace, or manually edit the database to troubleshoot.

### Chrome extension cannot connect

Confirm Flask is running at `127.0.0.1:5000`. In Chrome, open `chrome://extensions`, enable Developer mode, choose **Load unpacked**, and select `browser_extension`. Then follow the extension popup's opt-in controls. Browser context remains optional.

### Windows notifications do not appear

Notifications are best effort. Check Windows notification settings and Do Not Disturb/Focus Assist. A notification failure does not stop Flask; the dashboard remains the primary recommendation view.

## Development commands

Start the backend in one PowerShell terminal:

```powershell
cd backend
.\venv\Scripts\python.exe main.py
```

Start the frontend in another:

```powershell
cd frontend
npm run dev
```

Backend tests:

```powershell
cd backend
.\venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py"
```

Frontend helper tests, lint, and build:

```powershell
cd frontend
npm test
npm run lint
npm run build
```
