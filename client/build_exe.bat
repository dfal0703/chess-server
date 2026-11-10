@echo off
rem Builds a single chess-client.exe (no Python needed to run it). Run this on Windows, once.
rem Result: dist\chess-client.exe and dist\server.txt  (keep server.txt next to the exe)
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 was not found. Install it from https://www.python.org/downloads/ first.
  pause
  exit /b 1
)
py -m pip install --upgrade pyinstaller
if errorlevel 1 (
  echo Could not install PyInstaller.
  pause
  exit /b 1
)
py -m PyInstaller --onefile --noconfirm --clean --name chess-client client.py
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)
copy /y server.txt dist\server.txt >nul
echo.
echo Done: dist\chess-client.exe
echo Give friends BOTH dist\chess-client.exe and dist\server.txt (same folder).
pause
