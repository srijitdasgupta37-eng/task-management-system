@echo off
title ICC Bank ATM
setlocal
chcp 65001 >nul
cd /d "%~dp0"

rem ---------------------------------------------------------------------
rem  No labels and no "goto" on purpose: a batch file whose line endings
rem  were changed in transit (CRLF -> LF) fails on labels and can close the
rem  window instantly.  Everything here runs straight down, and the window
rem  always ends on a pause.
rem ---------------------------------------------------------------------

set "SCRIPT=%~dp0ATMmain.py"
set "LOG=%~dp0run-log.txt"
set "PYTHON="

echo ============================================================
echo   ICC Bank ATM
echo   Folder: %~dp0
echo ============================================================
echo.

if not exist "%SCRIPT%" (
    echo ATMmain.py was not found in the folder shown above.
    echo Extract the whole zip first, then double-click run.cmd.
    echo.
)

rem --- find Python 3.15, else any Python 3, else "python" ---------------
py -3.15 -c "import sys" >nul 2>&1
if not errorlevel 1 set "PYTHON=py -3.15"
if not defined PYTHON (
    py -3 -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PYTHON=py -3"
)
if not defined PYTHON (
    python -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PYTHON=python"
)
if not defined PYTHON (
    echo Python 3 was not found on this computer.
    echo Install Python 3.15 from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup.
    echo.
)

rem --- run the ATM ------------------------------------------------------
if defined PYTHON if exist "%SCRIPT%" (
    echo Using: %PYTHON%
    echo Starting the ATM. Close its window to come back here.
    echo ------------------------------------------------------------
    %PYTHON% "%SCRIPT%" > "%LOG%" 2>&1
)
set "CODE=%ERRORLEVEL%"

echo.
if exist "%LOG%" (
    type "%LOG%"
    echo.
)
if not "%CODE%"=="0" echo The program exited with code %CODE%.
echo ------------------------------------------------------------
echo Press any key to close this window.
pause >nul
endlocal
