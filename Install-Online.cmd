@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
pushd "%~dp0" || exit /b 1
echo Scanfolio 2.1.0 - Online installer - Windows x64 / Python 3.14
echo Close DeepSeek Harness before installing.
if not exist "setup.py" goto incomplete
if not exist "online.py" goto incomplete
if not exist "online.json" goto incomplete
if not exist "offline-lock.txt" goto incomplete
set "mode=--online --profile desktop --sample"
if /i "%~1"=="--check" set "mode=--check"
if /i "%~1"=="--download-only" set "mode=--download-only"
py -3.14 -V >nul 2>&1
if not errorlevel 1 goto launcher
if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" goto localpy
python -V >nul 2>&1
if errorlevel 1 goto nopy
python -I -B -X utf8 setup.py %mode%
goto done
:localpy
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -I -B -X utf8 setup.py %mode%
goto done
:launcher
py -3.14 -I -B -X utf8 setup.py %mode%
:done
if errorlevel 1 goto failed
if "%mode%"=="--online --profile desktop --sample" echo SUCCESS - Restart DeepSeek Harness and run scan_doctor.
popd
if "%~1"=="" pause
exit /b 0
:incomplete
echo Extract the entire online ZIP into a new folder first.
goto failed
:nopy
echo Please install standard CPython 3.14 x64 from https://www.python.org/downloads/windows/
:failed
echo Scanfolio did not finish. Check the error above and retry.
popd
if "%~1"=="" pause
exit /b 1
