@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python app.py --open --ifind
) else (
    py -3 app.py --open --ifind
)
if errorlevel 1 pause
