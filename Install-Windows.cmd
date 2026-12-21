@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
pushd "%~dp0" || exit /b 1
echo Scanfolio 2.1.0 - Windows x64 / Python 3.14
echo Please close DeepSeek Harness before installing.
if not exist "wheels\" goto incomplete
if not exist "weights\" goto incomplete
if not exist "offline-lock.txt" goto incomplete
py -3.14 -V >nul 2>&1
if not errorlevel 1 goto launcher
if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" goto localpy
python -I -X utf8 setup.py --profile desktop --sample
goto done
:localpy
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -I -X utf8 setup.py --profile desktop --sample
goto done
:launcher
py -3.14 -I -X utf8 setup.py --profile desktop --sample
:done
if errorlevel 1 goto failed
echo SUCCESS - Restart DeepSeek Harness and ask it to run scan_doctor.
popd
pause
exit /b 0
:incomplete
echo Extract the entire new ZIP into a new folder before running this file.
:failed
echo Install failed. Please keep the error above for troubleshooting.
popd
pause
exit /b 1
