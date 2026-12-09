@echo off
setlocal
cd /d "%~dp0"

set "PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=python"

echo Opening Twins showcase...
start "" cmd /c "ping -n 2 127.0.0.1 >nul & start http://127.0.0.1:8770/web/index.html"
"%PY%" -m http.server 8770
if errorlevel 1 start "" "%~dp0web\index.html"
pause
