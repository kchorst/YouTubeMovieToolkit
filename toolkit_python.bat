@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Shared selection for Toolkit launch and dependency setup.
set "SELECTED_PYTHON="
if defined TOOLKIT_PYTHON goto explicit
for /f "usebackq delims=" %%I in (`py -3.12-64 -c "import sys; print(sys.executable)" 2^>nul`) do if not defined SELECTED_PYTHON set "SELECTED_PYTHON=%%I"
if defined SELECTED_PYTHON goto verify
for /f "usebackq delims=" %%I in (`python -c "import sys; print(sys.executable)" 2^>nul`) do if not defined SELECTED_PYTHON set "SELECTED_PYTHON=%%I"
goto verify

:explicit
set "SELECTED_PYTHON=%TOOLKIT_PYTHON%"

:verify
if not defined SELECTED_PYTHON goto unavailable
if not exist "%SELECTED_PYTHON%" goto unavailable
"%SELECTED_PYTHON%" -c "import struct,sys; sys.exit(sys.platform != 'win32' or sys.version_info[:2] != (3,12) or struct.calcsize('P') != 8)" >nul 2>&1
if errorlevel 1 goto unavailable
endlocal & set "PYTHON_EXE=%SELECTED_PYTHON%" & exit /b 0

:unavailable
echo ERROR: YouTube Video Toolkit requires 64-bit Python 3.12 for Windows.
echo Install Python 3.12 x64 with the Python launcher, or set TOOLKIT_PYTHON
echo to the full path of the Python 3.12 python.exe you want to use.
exit /b 1
