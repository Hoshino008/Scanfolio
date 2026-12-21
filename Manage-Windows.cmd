@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
if not defined SCANFOLIO_HOME set "SCANFOLIO_HOME=%USERPROFILE%\.scanfolio"
if not exist "%SCANFOLIO_HOME%\engine\manage.py" (
 echo Please run Install-Windows.cmd first.
 pause
 exit /b 1
)
if /i "%~1"=="--doctor" (
 "%SCANFOLIO_HOME%\venv\Scripts\python.exe" -I -X utf8 "%SCANFOLIO_HOME%\engine\manage.py" --doctor
) else (
 "%SCANFOLIO_HOME%\venv\Scripts\python.exe" -I -X utf8 "%SCANFOLIO_HOME%\engine\manage.py"
)
if errorlevel 1 pause
endlocal
