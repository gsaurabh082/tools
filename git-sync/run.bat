@echo off
cd /d "%~dp0"
if not exist config.json (
  echo config.json not found. Copy config.example.json to config.json and edit it first.
  exit /b 1
)
python git_sync.py %*
