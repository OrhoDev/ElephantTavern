@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 scripts\start.py %*
  exit /b %ERRORLEVEL%
)
python scripts\start.py %*
exit /b %ERRORLEVEL%
