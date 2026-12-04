@echo off
title Jira restore owners
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restore-owners.ps1"
pause
