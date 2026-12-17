@echo off
rem Impedance Test Panel launcher: checks the required software, then starts the app.
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 goto nopython
python -c "import sys" >nul 2>nul
if errorlevel 1 goto nopython

where pythonw >nul 2>nul
if errorlevel 1 (
    python "%~dp0software\start.py" %*
) else (
    start "" pythonw "%~dp0software\start.py" %*
)
exit /b

:nopython
echo.
echo  Python 3 (64-bit) was not found on this PC.
echo  It is needed to run the Impedance Test Panel.
echo.
where winget >nul 2>nul
if errorlevel 1 goto manual
choice /c YN /m " Install Python 3.12 now with winget"
if errorlevel 2 goto manual
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
echo.
echo  Python installed. Close this window and double-click run.bat again.
pause
exit /b

:manual
echo  Download the Windows installer (64-bit) from https://www.python.org/downloads/windows/
echo  and tick "Add python.exe to PATH" during the installation. Then start run.bat again.
start "" https://www.python.org/downloads/windows/
pause
