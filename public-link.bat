@echo off
rem Prints the current public link (the address changes when the computer or Docker restarts).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\public-link.ps1"
pause
