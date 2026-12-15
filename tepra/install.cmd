@echo off
setlocal
cd /d "%~dp0"
echo 1. Codex
echo 2. Claude Code
echo 3. Both
choice /C 123 /M "Install tepra-print for"
set "pick=%errorlevel%"
if "%pick%"=="1" call :install ".codex"
if "%pick%"=="2" call :install ".claude"
if "%pick%"=="3" (
  call :install ".codex"
  call :install ".claude"
)
pause
exit /b
:install
set "dest=%USERPROFILE%\%~1\skills\tepra-print"
if exist "%dest%" (
  echo Already exists. No changes to "%dest%"
  exit /b
)
if not exist "tepra-print\scripts\tepra.ps1" (
  echo Extract the entire ZIP before installing.
  exit /b 1
)
xcopy "tepra-print" "%dest%\" /I /E /Q >nul
if errorlevel 1 (
  echo Installation failed for "%dest%"
  exit /b 1
)
echo Installed "%dest%". Start a new AI session.
exit /b 0
