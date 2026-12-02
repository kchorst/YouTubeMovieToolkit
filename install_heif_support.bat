@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
call "%~dp0toolkit_python.bat"
if errorlevel 1 goto fail
echo Installing HEIF/HEIC photo support in "%PYTHON_EXE%"
"%PYTHON_EXE%" -m pip install pillow-heif==1.8.1
if errorlevel 1 goto fail
"%PYTHON_EXE%" -c "from pillow_heif import register_heif_opener; register_heif_opener(); print('HEIF/HEIC decoder loaded correctly')"
if errorlevel 1 goto fail
echo HEIF/HEIC decoder installed.
pause
exit /b 0

:fail
echo HEIF/HEIC setup did not complete. Check the errors above.
pause
exit /b 1
