@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "launch.cmd" (
 echo Please extract the entire Scanfolio ZIP first.
 pause
 exit /b 1
)
call launch.cmd offline "%~1"
set "result=%errorlevel%"
popd
if "%~1"=="" pause
exit /b %result%
