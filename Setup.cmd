@echo off
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0deployment\setup.ps1"
pause
