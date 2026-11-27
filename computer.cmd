@echo off
setlocal
set "SCRIPT=%USERPROFILE%\.local\share\termux-agent\computer.py"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "%SCRIPT%" %*
) else (
  python "%SCRIPT%" %*
)
