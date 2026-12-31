@echo off
cd /d "%~dp0"
if exist "dist\DeskIconBox.exe" (
  start "" "dist\DeskIconBox.exe"
) else (
  where pythonw >nul 2>nul
  if %errorlevel%==0 (start "" pythonw main.py) else (start "" python main.py)
)
