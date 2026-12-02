@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
call "%~dp0toolkit_python.bat"
if errorlevel 1 goto fail
"%PYTHON_EXE%" -c "import customtkinter" >nul 2>&1
if errorlevel 1 goto dependencies
for %%I in ("%PYTHON_EXE%") do set "PYTHONW_EXE=%%~dpIpythonw.exe"
if exist "%PYTHONW_EXE%" (
    start "" "%PYTHONW_EXE%" "%~dp0startup_guard.py" %*
    if errorlevel 1 goto fail
    exit /b 0
)
"%PYTHON_EXE%" "%~dp0startup_guard.py" %*
if errorlevel 1 goto fail
exit /b 0

:dependencies
echo ERROR: Toolkit GUI dependencies are missing in "%PYTHON_EXE%".
echo Install the required packages with:
echo   "%PYTHON_EXE%" -m pip install -r "%~dp0requirements.txt"

:fail
pause
exit /b 1
