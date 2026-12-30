@echo off
rem Opens the installed FocusAI app.
set "APP=%LOCALAPPDATA%\Programs\FocusAI\focusai.exe"
if exist "%APP%" (
    start "" "%APP%"
    exit /b 0
)
echo FocusAI is not installed yet. Run release\FocusAI-Setup.exe first.
echo To build it, run packaging\build_desktop.ps1. README.md has the details.
pause
exit /b 1
