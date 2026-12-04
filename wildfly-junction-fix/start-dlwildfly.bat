@echo off
rem Starts DLWildFly through the C:\dw2 junction so paths stay space-free.
rem See create-junction.bat for why this is needed.

call "%~dp0create-junction.bat"
echo.
echo Starting DLWildFly via C:\dw2 ...
call C:\dw2\SerphyDose\servers\DLWildFly\bin\standalone.bat
