@echo off
setlocal
cd /d "%~dp0"
set "BUILD=0"
findstr /r /c:"^SERVE_FRONTEND *= *True" backend\config.py >nul 2>&1
if not errorlevel 1 set "BUILD=1"
if "%BUILD%"=="1" (
  if not exist frontend\node_modules (
    pushd frontend
    call npm ci || goto failed
    popd
  )
  pushd frontend
  call npm run build || goto failed
  popd
)
set "PYTHON=python"
if exist "D:\software\Miniconda\envs\models_cu132\python.exe" set "PYTHON=D:\software\Miniconda\envs\models_cu132\python.exe"
"%PYTHON%" -u backend\server.py
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
