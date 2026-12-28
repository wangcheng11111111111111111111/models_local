@echo off
setlocal
cd /d "%~dp0"
title Local Chat

if not exist "app\LocalChat.exe" (
  echo Missing app\LocalChat.exe
  pause
  exit /b 1
)

set "LOCAL_CHAT_ROOT=%~dp0"
set "LOCAL_CHAT_SERVE_FRONTEND=1"
set "LOCAL_CHAT_OPEN_BROWSER=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PATH=%~dp0app;%PATH%"
set "HF_HUB_OFFLINE=1"

"%~dp0app\LocalChat.exe"
if errorlevel 1 (
  echo.
  echo Local Chat exited with an error.
  pause
)
endlocal
