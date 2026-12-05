@echo off
chcp 65001 >nul
rem Double-click launcher: restart the board (it re-scans local AI agents on startup) and open it.
set "DIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%DIR%dash_stop.ps1" >nul 2>&1
start "" /min py -X utf8 "%DIR%dash_server.py"
ping -n 3 127.0.0.1 >nul
start "" "http://127.0.0.1:8765/?v=%RANDOM%%RANDOM%"
