@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
where python.exe >nul 2>nul
if errorlevel 1 (
  py -3 scripts\manage.py benchmark %*
) else (
  python scripts\manage.py benchmark %*
)
set "LAB_EXIT=%errorlevel%"
if "%LAB_EXIT%"=="0" goto done
echo Exit code %LAB_EXIT%
pause
:done
exit /b %LAB_EXIT%
