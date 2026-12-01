@echo off
rem Launch the GUI without a console window (double-click me).
rem NOTE: must prefer D:\python311 explicitly. PATH order can put a python
rem without tkinter first (e.g. bundled 3.13), which dies instantly -> "flash close".
cd /d "%~dp0"
if exist "D:\python311\pythonw.exe" (
  start "" "D:\python311\pythonw.exe" "%~dp0gui.py"
  exit /b 0
)
where pythonw >nul 2>nul
if errorlevel 1 (
  start "" python "%~dp0gui.py"
) else (
  start "" pythonw "%~dp0gui.py"
)
