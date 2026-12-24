@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Preview -Desktop %*
if errorlevel 1 pause
