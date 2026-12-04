@echo off
title Jira change status
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0change-status.ps1"
pause
