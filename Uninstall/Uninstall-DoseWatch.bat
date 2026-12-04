@echo off
setlocal
set "SCRIPT=%~dp0Uninstall-DoseWatch.ps1"
if not exist "%SCRIPT%" (
  echo Missing uninstall script: "%SCRIPT%"
  pause
  exit /b 1
)

net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator access. Accept the Windows UAC prompt.
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%"
echo.
echo DoseWatch cleanup finished.
pause
