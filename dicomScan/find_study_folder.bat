@echo off
REM Double-click this file. It will run find_study_folder.sh (bash script, no Python needed):
REM   1) Ask you to type/paste the folder path to search
REM   2) Ask you to type/paste the StudyInstanceUID to look for
REM   3) Run the search and print results in this window (it stays open at the end)
REM
REM Kept deliberately simple/linear (no nested FOR loops or pipes inside blocks) -- those patterns
REM are fragile in batch and were causing this window to close instantly on error.

setlocal enabledelayedexpansion
set SCRIPT_DIR=%~dp0

echo ============================================
echo  find_study_folder
echo  script folder: %SCRIPT_DIR%
echo ============================================
echo.

if not exist "%SCRIPT_DIR%find_study_folder.sh" (
    echo ERROR: find_study_folder.sh not found next to this .bat file.
    echo Expected at: %SCRIPT_DIR%find_study_folder.sh
    goto :theend
)

REM --- Locate bash. Check known Git-for-Windows install paths first (these are always real
REM --- MSYS bash and understand "C:\..." paths directly). Deliberately NOT using generic
REM --- "where bash" here: on many Windows machines that resolves to the WSL launcher stub in
REM --- System32, which needs "/mnt/c/..." paths instead and broke this script before.
set BASH_CMD=
set USE_WSL=0

if exist "%ProgramFiles%\Git\bin\bash.exe" (
    set BASH_CMD="%ProgramFiles%\Git\bin\bash.exe"
    goto :bash_found
)
if exist "%ProgramFiles(x86)%\Git\bin\bash.exe" (
    set BASH_CMD="%ProgramFiles(x86)%\Git\bin\bash.exe"
    goto :bash_found
)
if exist "%ProgramFiles%\Git\usr\bin\bash.exe" (
    set BASH_CMD="%ProgramFiles%\Git\usr\bin\bash.exe"
    goto :bash_found
)
if exist "%LocalAppData%\Programs\Git\bin\bash.exe" (
    set BASH_CMD="%LocalAppData%\Programs\Git\bin\bash.exe"
    goto :bash_found
)

REM --- No Git Bash found. Try WSL instead (needs Windows-to-WSL path translation). ---
where wsl >nul 2>nul
if %ERRORLEVEL%==0 (
    set BASH_CMD=wsl bash
    set USE_WSL=1
    goto :bash_found
)

echo ERROR: No bash shell found (checked Git for Windows install locations and WSL).
echo Fix: install Git for Windows (includes Git Bash) from
echo https://git-scm.com/download/win -- or enable WSL.
goto :theend

:bash_found
echo Using: %BASH_CMD%
echo.

set ROOT=
set /p ROOT=Paste/type the FOLDER PATH to search, then press Enter:
if "%ROOT%"=="" (
    echo No folder entered. Exiting.
    goto :theend
)
set ROOT=%ROOT:"=%

if not exist "%ROOT%\" (
    echo ERROR: That folder does not exist: %ROOT%
    goto :theend
)

set STUDY_UID=
set /p STUDY_UID=Paste/type the StudyInstanceUID to search for, then press Enter:
if "%STUDY_UID%"=="" (
    echo No StudyInstanceUID entered. Exiting.
    goto :theend
)

echo.
if "%USE_WSL%"=="1" goto :run_wsl
%BASH_CMD% "%SCRIPT_DIR%find_study_folder.sh" "%ROOT%" "%STUDY_UID%"
goto :after_run

:run_wsl
set WROOT=
for /f "usebackq delims=" %%W in (`wsl wslpath "%ROOT%"`) do set WROOT=%%W
set WSCRIPT=
for /f "usebackq delims=" %%S in (`wsl wslpath "%SCRIPT_DIR%find_study_folder.sh"`) do set WSCRIPT=%%S
wsl bash "%WSCRIPT%" "%WROOT%" "%STUDY_UID%"

:after_run
echo.
echo ---- end of output ----

:theend
echo.
echo ============================================
echo Finished. Press any key to close this window.
echo ============================================
pause
endlocal
