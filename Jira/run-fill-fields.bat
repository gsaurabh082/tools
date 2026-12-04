@echo off
title Jira fill Resolution / Verification fields
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0fill-fields.ps1"
pause
