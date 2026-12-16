@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import sys,tkinter;assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto try_python
py -3 "%~dp0PatchDesk.pyw"
if errorlevel 1 goto failed
exit /b 0
:try_python
python "%~dp0PatchDesk.pyw"
if errorlevel 1 goto failed
exit /b 0
:failed
echo Check the error above and the setup log in "%LOCALAPPDATA%\PatchDeskDemo".
pause
exit /b 1
