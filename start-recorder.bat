@echo off
rem  Starts AC Recorder: a tray icon, the status overlay and the dashboard on this computer.
rem  Double-click it, or run it with --quiet from Content Manager (no message if it is already running).
rem  The first run sets up a private Python environment (.venv) and needs internet.
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" goto have_venv
echo Setting up AC Recorder for the first time. This takes a minute.
call :find_python
if not defined PY goto no_python
%PY% -m venv .venv
if errorlevel 1 goto fail

:have_venv
rem  Install the requirements on the first run and again whenever requirements.txt changes.
fc /b requirements.txt ".venv\requirements-installed.txt" >nul 2>&1
if not errorlevel 1 goto check
echo Installing requirements ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto fail
copy /y requirements.txt ".venv\requirements-installed.txt" >nul

:check
".venv\Scripts\python.exe" -c "import recorder.tray, pystray, PIL"
if errorlevel 1 goto fail

rem  pythonw = no console window. The icon appears near the clock.
start "" ".venv\Scripts\pythonw.exe" -m recorder.tray %*
exit /b 0

:find_python
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=py -3"
if defined PY goto :eof
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=python"
goto :eof

:no_python
echo.
echo Python 3.10 or newer was not found.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
echo then double-click this file again.
pause
exit /b 1

:fail
echo.
echo Something went wrong: see the messages above.
pause
exit /b 1
