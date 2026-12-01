@echo off
setlocal
title L4D2 Addon Manager
cd /d "%~dp0"

where python >nul 2>nul
if not errorlevel 1 goto RUN
where py >nul 2>nul
if not errorlevel 1 goto RUNPY

echo.
echo   Python was not found on this computer.
echo   Install Python 3.9 or newer from:
echo       https://www.python.org/downloads/
echo   During setup tick: Add python.exe to PATH
echo.
pause
exit /b 1

:RUNPY
py -3 app.py
goto DONE

:RUN
python app.py
goto DONE

:DONE
if errorlevel 1 pause
exit /b 0
