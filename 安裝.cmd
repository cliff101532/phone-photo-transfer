@echo off
rem Run setup.ps1 with built-in Windows PowerShell; keep the window open to read messages.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
