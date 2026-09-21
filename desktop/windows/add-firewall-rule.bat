@echo off
setlocal
set "RULE=ElephantTavern Phone Access"
set "EXE=%~dp0ElephantTavern.exe"

if not exist "%EXE%" (
  echo Could not find ElephantTavern.exe next to this script.
  pause
  exit /b 1
)

net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator so Windows Firewall can allow phone access on Private networks.
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

netsh advfirewall firewall delete rule name="%RULE%" >nul 2>&1
netsh advfirewall firewall add rule name="%RULE%" dir=in action=allow enable=yes program="%EXE%" protocol=TCP localport=8000,8443 profile=private
if errorlevel 1 (
  echo Failed to add firewall rule "%RULE%".
  pause
  exit /b 1
)
echo Added "%RULE%" for:
echo   %EXE%
echo Inbound TCP 8000 (PC) and 8443 (phone HTTPS), Private profile only.
pause
