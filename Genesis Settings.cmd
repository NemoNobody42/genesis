@echo off
cd /d "%~dp0"
python windows_launcher.py settings
if errorlevel 1 pause
