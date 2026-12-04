@echo off
cd /d "%~dp0"
echo Launching ZhanulMicro virtual microphone setup (Administrator rights required)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File ""%~dp0scripts\setup_kokoromicro.ps1""' -Verb RunAs"
