@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\demo_mail.py send-test
echo Wait one minute, then refresh the dashboard. Only the authorized mailbox receives this synthetic email.
pause
