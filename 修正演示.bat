@echo off
rem Interactive-revise demo: change C1 from 22pF to 100nF, then regenerate.
rem (.bat content must stay ASCII, hence the English instruction; the
rem  mock_revise parser accepts both "C1 to 100nF" and Chinese.)
chcp 65001 >nul
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul
if errorlevel 1 set "PY=py"

echo === Interactive revise demo: C1 22pF -> 100nF ===
echo.
%PY% src\pipeline.py "Arduino minimal system board" --revise "C1 to 100nF"
echo.
echo Regenerated. Open out\board.kicad_pro in KiCad to see the result.
pause
