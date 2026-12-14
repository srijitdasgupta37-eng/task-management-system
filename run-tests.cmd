@echo off
title ICC Bank ATM - tests
setlocal
chcp 65001 >nul
cd /d "%~dp0"

rem Straight down, no labels: see the note in run.cmd.

set "PYTHON="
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
    echo Python 3 was not found. Install Python 3.15 and try again.
    echo.
)

if defined PYTHON echo Running the test suites with %PYTHON%
if defined PYTHON echo ------------------------------------------------------------

if defined PYTHON %PYTHON% -W error::DeprecationWarning test_atm_core.py
if defined PYTHON if errorlevel 1 echo ^>^>^> CORE TESTS FAILED
echo.
if defined PYTHON %PYTHON% -W error::DeprecationWarning test_atm_gui.py
if defined PYTHON if errorlevel 1 echo ^>^>^> GUI TESTS FAILED

echo.
echo Done. Scroll up to read the result of each suite.
echo Press any key to close this window.
pause >nul
endlocal
