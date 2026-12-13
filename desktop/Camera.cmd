@echo off
cd /d "%~dp0data" || exit /b 1
chcp 65001 >nul
runtime\python.exe -B -X utf8 optical.py
if errorlevel 1 pause
