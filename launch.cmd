@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
echo Scanfolio 2.2.1 - Windows x64 / CPython 3.11-3.14
if not exist "setup.py" goto incomplete
if not exist "wheels-lock.json" goto incomplete
if /i "%~1"=="online" goto online
if /i not "%~1"=="offline" goto incomplete
if not exist "wheels\" goto incomplete
if not exist "weights\" goto incomplete
set "flags=--profile desktop --sample"
goto options
:online
if not exist "online.py" goto incomplete
if not exist "online.json" goto incomplete
set "flags=--online --profile desktop --sample"
:options
if "%~2"=="" (
 echo Close DeepSeek Harness before installing.
) else if /i "%~2"=="--check" (
 set "flags=--check"
) else if /i "%~1:%~2"=="online:--download-only" (
 set "flags=--download-only"
) else (
 echo Unknown option.
 exit /b 2
)
set "probe=import sys,sysconfig;sys.exit(0 if sys.implementation.name=='cpython' and sys.version_info[:2] in [(3,11),(3,12),(3,13),(3,14)] and sysconfig.get_platform()=='win-amd64' and not sysconfig.get_config_var('Py_GIL_DISABLED') else 1)"
for %%V in (14 13 12 11) do (
 py -3.%%V -I -B -c "%probe%" >nul 2>&1
 if not errorlevel 1 (
  py -3.%%V -I -B -X utf8 setup.py %flags%
  goto done
 )
 for %%P in ("%LOCALAPPDATA%\Programs\Python\Python3%%V\python.exe" "%ProgramFiles%\Python3%%V\python.exe") do (
  if exist "%%~P" (
   "%%~P" -I -B -c "%probe%" >nul 2>&1
   if not errorlevel 1 (
    "%%~P" -I -B -X utf8 setup.py %flags%
    goto done
   )
  )
 )
)
python -I -B -c "%probe%" >nul 2>&1
if errorlevel 1 (
 echo Install standard CPython 3.11-3.14 x64 from https://www.python.org/downloads/windows/
 exit /b 1
)
python -I -B -X utf8 setup.py %flags%
:done
if errorlevel 1 (
 echo Scanfolio did not finish. Check the error above and retry.
 exit /b 1
)
if "%~2"=="" echo SUCCESS - Restart DeepSeek Harness and run scan_doctor.
exit /b 0
:incomplete
echo Extract the complete ZIP and run Install-Online.cmd or Install-Windows.cmd.
exit /b 1
