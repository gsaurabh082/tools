@echo off
title Jira bulk resolve
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0resolve-issues.ps1"
pause
