@echo off
rem Checks for what ACR Map Generator needs on Windows and installs what is missing (scripts\setup-windows.ps1).
rem   setup-windows.cmd            check, ask, install
rem   setup-windows.cmd -Check     only report
rem   setup-windows.cmd -Yes       install without asking
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup-windows.ps1" %*
set rc=%ERRORLEVEL%
if "%~1"=="" pause
exit /b %rc%
