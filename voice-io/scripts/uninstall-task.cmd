@echo off
rem ASCII only on purpose: cmd misreads UTF-8 text in batch files.
setlocal
set "PS=pwsh"
where pwsh >nul 2>nul || set "PS=powershell"
%PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall-task.ps1"
pause
