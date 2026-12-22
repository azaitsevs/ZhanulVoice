@echo off
cd /d "%~dp0.."
set PYTHONUTF8=1
echo Building ZhanulVoice portable Windows release...
if exist "%~dp0..\.venv\Scripts\python.exe" (
    "%~dp0..\.venv\Scripts\python.exe" -X utf8 "%~dp0build_release_exe.py" %*
) else (
    python -X utf8 "%~dp0build_release_exe.py" %*
)
echo.
echo Output installer: dist\ZhanulVoice-Setup.exe
pause
