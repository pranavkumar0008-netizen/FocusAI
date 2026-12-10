@echo off
setlocal EnableExtensions
set "FOCUSAI_ROOT=%~dp0"
set "FOCUSAI_PYTHON=%FOCUSAI_ROOT%backend\venv\Scripts\python.exe"

echo Starting FocusAI from: %FOCUSAI_ROOT%
echo Running preflight checks...
call "%FOCUSAI_ROOT%check_focusai.bat"
if errorlevel 1 (
    echo.
    echo Fix the FAIL checks above, then run this launcher again.
    if /I not "%~1"=="--dry-run" pause
    exit /b 1
)

set "BACKEND_BUSY=0"
set "FRONTEND_BUSY=0"
call :CHECK_PORT 5000
if errorlevel 1 (
    set "BACKEND_BUSY=1"
    echo WARNING: Not starting a backend because port 5000 is occupied or could not be checked.
)
call :CHECK_PORT 5173
if errorlevel 1 (
    set "FRONTEND_BUSY=1"
    echo WARNING: Not starting Vite because port 5173 is occupied or could not be checked.
)

if /I "%~1"=="--dry-run" goto DRY_RUN

if "%BACKEND_BUSY%"=="0" (
    start "FocusAI Backend" /D "%FOCUSAI_ROOT%backend" "%ComSpec%" /k ""%FOCUSAI_PYTHON%" -u main.py"
    echo Backend terminal opened. Expected API: http://127.0.0.1:5000
) else (
    echo Check whether FocusAI is already using the backend. If not, free port 5000 before starting it.
)

if "%FRONTEND_BUSY%"=="0" (
    start "FocusAI Frontend" /D "%FOCUSAI_ROOT%frontend" "%ComSpec%" /k "npm run dev"
    echo Frontend terminal opened. Expected dashboard: http://localhost:5173
) else (
    echo Port 5173 is occupied. Vite is configured to stop instead of selecting another port.
    echo Check whether FocusAI is already running. Otherwise identify and close the process using 5173, then rerun this launcher.
)

echo.
echo Keep both service terminals open. The dashboard URL is http://localhost:5173.
echo If a service did not start, read its terminal or run check_focusai.bat for diagnostics.
exit /b 0

:DRY_RUN
echo.
echo Dry run only - no service process was started.
if "%BACKEND_BUSY%"=="0" echo Would open a backend terminal in "%FOCUSAI_ROOT%backend" and run: venv\Scripts\python.exe -u main.py
if "%FRONTEND_BUSY%"=="0" echo Would open a frontend terminal in "%FOCUSAI_ROOT%frontend" and run: npm run dev
exit /b 0

:CHECK_PORT
where.exe powershell.exe >nul 2>&1
if errorlevel 1 exit /b 1
powershell.exe -NoProfile -Command "$addresses = @([System.Net.IPAddress]::Loopback, [System.Net.IPAddress]::IPv6Loopback); foreach ($address in $addresses) { $listener = $null; try { $listener = [System.Net.Sockets.TcpListener]::new($address, %~1); $listener.Start(); $listener.Stop() } catch { if ($listener) { $listener.Stop() }; exit 1 } }; exit 0" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
