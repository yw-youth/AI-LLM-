@echo off
rem Launch the GUI without a console window (double-click me).
rem pythonw = windowless python; fall back to python if absent.
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  start "" python "%~dp0gui.py"
) else (
  start "" pythonw "%~dp0gui.py"
)
