@echo off
setlocal EnableExtensions

rem Applies the local-only dev patches (local-patch.sh) via Git Bash.
rem Usage:
rem   patch.bat            (defaults to "apply")
rem   patch.bat apply
rem   patch.bat revert     (run before git add / commit / push)
rem   patch.bat status

set "SH=%~dp0local-patch.sh"
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=apply"

rem Prefer Git for Windows bash; fall back to any bash on PATH.
set "BASH="
if exist "%ProgramFiles%\Git\bin\bash.exe" set "BASH=%ProgramFiles%\Git\bin\bash.exe"
if not defined BASH if exist "%ProgramFiles(x86)%\Git\bin\bash.exe" set "BASH=%ProgramFiles(x86)%\Git\bin\bash.exe"
if not defined BASH if exist "%LocalAppData%\Programs\Git\bin\bash.exe" set "BASH=%LocalAppData%\Programs\Git\bin\bash.exe"
if not defined BASH for %%B in (bash.exe) do if not defined BASH set "BASH=%%~$PATH:B"

set "LOG=%~dp0patch-log.txt"
echo ===== patch.bat run %DATE% %TIME% ===== > "%LOG%"
echo ACTION=%ACTION% >> "%LOG%"
echo SH=%SH% >> "%LOG%"
echo BASH=%BASH% >> "%LOG%"

if not defined BASH (
  echo Could not find Git Bash. Install Git for Windows from https://git-scm.com/download/win >> "%LOG%"
  echo Could not find Git Bash. Install Git for Windows from https://git-scm.com/download/win
  echo or add bash.exe to PATH, then re-run: patch.bat %*
  echo.
  echo Log written to: %LOG%
  pause
  exit /b 1
)

if not exist "%SH%" (
  echo ERROR: script not found: %SH% >> "%LOG%"
  echo ERROR: script not found: %SH%
  echo.
  echo Log written to: %LOG%
  pause
  exit /b 1
)

echo Running: "%BASH%" "%SH%" %ACTION% >> "%LOG%"
"%BASH%" "%SH%" %ACTION% >> "%LOG%" 2>&1
set "RESULT=%ERRORLEVEL%"
echo Exit code: %RESULT% >> "%LOG%"

echo.
echo ---- Output ----
type "%LOG%"
echo -----------------
echo.
echo Exit code: %RESULT%
echo Log saved to: %LOG%
pause
exit /b %RESULT%
