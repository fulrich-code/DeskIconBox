@echo off
REM Builds dist\DeskIconBox.exe with PyInstaller (Python 3.12 + PySide6)
cd /d "%~dp0"
set "PY=py -3.12"
%PY% --version >nul 2>nul || set "PY=python"
%PY% -m pip install --user -q -r requirements.txt pyinstaller || goto :failed
%PY% make_icon.py
%PY% -m PyInstaller DeskIconBox.spec --noconfirm --clean --distpath dist --workpath "%TEMP%\deskiconbox_build" || goto :failed
echo Self-test...
dist\DeskIconBox.exe --selftest
if errorlevel 1 goto :failed
echo.
echo Done: dist\DeskIconBox.exe
pause
exit /b 0
:failed
echo BUILD/TEST FAILED
pause
exit /b 1
