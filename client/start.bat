@echo off
rem Chess client launcher: double-click this file. Needs Python 3.8+ (not needed if you use chess-client.exe).
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py client.py %*
) else (
  where python >nul 2>nul
  if not errorlevel 1 (
    python client.py %*
  ) else (
    echo Python 3 was not found.
    echo Install Python 3.8 or newer from https://www.python.org/downloads/
    echo and check "Add python.exe to PATH" on the first setup screen.
  )
)
echo.
pause
