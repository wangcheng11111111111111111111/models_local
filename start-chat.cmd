@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist "D:\software\Miniconda\envs\models_cu132\python.exe" set "PYTHON=D:\software\Miniconda\envs\models_cu132\python.exe"
"%PYTHON%" -u backend\server.py
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
