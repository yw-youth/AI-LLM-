@echo off
rem Open the generated KiCad project in KiCad (double-click me).
rem KiCad path follows this repo's convention: D:\Kicad\bin\kicad.exe
start "" "D:\Kicad\bin\kicad.exe" "%~dp0out\board.kicad_pro"
