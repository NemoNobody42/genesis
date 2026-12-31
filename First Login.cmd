@echo off
cd /d "%~dp0"
python windows_launcher.py password
if errorlevel 1 pause
