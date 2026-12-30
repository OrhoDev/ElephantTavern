@echo off
setlocal
cd /d "%~dp0"
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo ElephantTavern needs Python 3.10 or newer, and this computer does not have it.
  echo.
  echo Easiest: use the Windows setup instead. It needs nothing else.
  echo   https://github.com/OrhoDev/ElephantTavern/releases
  echo Or install Python from https://www.python.org/downloads/ and start this file again.
  echo.
  pause
  exit /b 1
)
%PY% scripts\start.py %*
if errorlevel 1 (
  echo.
  echo ElephantTavern stopped. The lines above say why.
  pause
  exit /b 1
)
