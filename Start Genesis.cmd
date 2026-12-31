@echo off
cd /d "%~dp0"
python windows_launcher.py start
if errorlevel 1 pause
