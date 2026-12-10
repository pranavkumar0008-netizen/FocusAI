@echo off
setlocal EnableExtensions
set "FOCUSAI_ROOT=%~dp0"
set /a FAILURES=0
set /a WARNINGS=0

echo FocusAI preflight checks
echo Project folder: %FOCUSAI_ROOT%
echo.

if exist "%FOCUSAI_ROOT%backend\venv\Scripts\python.exe" (
    echo PASS  Backend virtual-environment Python is present.
    "%FOCUSAI_ROOT%backend\venv\Scripts\python.exe" --version
) else (
    echo FAIL  Backend virtual environment is missing.
    echo       From the backend folder run: py -3 -m venv venv
    echo       Then run: venv\Scripts\python.exe -m pip install -r requirements.txt
    set /a FAILURES+=1
)

where.exe node.exe >nul 2>&1
if errorlevel 1 (
    echo FAIL  Node.js was not found on PATH.
    set /a FAILURES+=1
) else (
    echo PASS  Node.js is available.
    node --version
)

where.exe npm.cmd >nul 2>&1
if errorlevel 1 (
    echo FAIL  npm was not found on PATH.
    set /a FAILURES+=1
) else (
    echo PASS  npm is available.
    call npm --version
)

if exist "%FOCUSAI_ROOT%frontend\package.json" (
    echo PASS  Frontend package.json is present.
) else (
    echo FAIL  Frontend package.json is missing.
    set /a FAILURES+=1
)

if exist "%FOCUSAI_ROOT%frontend\node_modules\vite\bin\vite.js" (
    echo PASS  Frontend dependencies appear installed.
) else (
    echo FAIL  Frontend dependencies are missing or incomplete.
    echo       From the frontend folder run: npm ci
    set /a FAILURES+=1
)

if exist "%FOCUSAI_ROOT%backend\main.py" (
    echo PASS  Backend entry point is present.
) else (
    echo FAIL  backend\main.py is missing.
    set /a FAILURES+=1
)

if exist "%FOCUSAI_ROOT%frontend\src\App.jsx" (
    echo PASS  Frontend application entry point is present.
) else (
    echo FAIL  frontend\src\App.jsx is missing.
    set /a FAILURES+=1
)

if exist "%FOCUSAI_ROOT%browser_extension\manifest.json" (
    echo PASS  Optional browser extension manifest is present.
) else (
    echo WARN  Optional browser extension files were not found.
    set /a WARNINGS+=1
)

call :CHECK_PORT 5000
if errorlevel 2 (
    echo WARN  Could not check port 5000; verify it manually.
    set /a WARNINGS+=1
) else if errorlevel 1 (
    echo WARN  Port 5000 is occupied. The backend may already be running or another app may use it.
    set /a WARNINGS+=1
) else (
    echo PASS  Port 5000 appears available.
)

call :CHECK_PORT 5173
if errorlevel 2 (
    echo WARN  Could not check port 5173; verify it manually.
    set /a WARNINGS+=1
) else if errorlevel 1 (
    echo WARN  Port 5173 is occupied. Vite may already be running or another app may use it.
    set /a WARNINGS+=1
) else (
    echo PASS  Port 5173 appears available.
)

echo.
if %FAILURES% GTR 0 (
    echo Result: FAIL - %FAILURES% required checks failed; %WARNINGS% warnings.
    exit /b 1
)
if %WARNINGS% GTR 0 (
    echo Result: WARNING - required files are present; review %WARNINGS% warnings.
    exit /b 0
)
echo Result: PASS - all required checks passed.
exit /b 0

:CHECK_PORT
where.exe powershell.exe >nul 2>&1
if errorlevel 1 exit /b 2
powershell.exe -NoProfile -Command "$addresses = @([System.Net.IPAddress]::Loopback, [System.Net.IPAddress]::IPv6Loopback); foreach ($address in $addresses) { $listener = $null; try { $listener = [System.Net.Sockets.TcpListener]::new($address, %~1); $listener.Start(); $listener.Stop() } catch { if ($listener) { $listener.Stop() }; exit 1 } }; exit 0" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
