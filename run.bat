@echo off
REM Desktop Sorter launcher - ASCII only on purpose
title Desktop Sorter
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
for %%f in ("%~dp0*.py") do "%PY%" "%%~f"
if errorlevel 1 pause
