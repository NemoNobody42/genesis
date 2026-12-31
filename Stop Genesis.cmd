@echo off
cd /d "%~dp0"
python windows_launcher.py stop
if errorlevel 1 pause
