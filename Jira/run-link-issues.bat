@echo off
title Jira link issues to SD-19034
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0link-issues.ps1"
pause
