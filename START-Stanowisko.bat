@echo off
rem RaceCoach - stanowisko kursanta (agent + Assetto Corsa). Uruchom dwuklikiem.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\station-start.ps1" %*
echo.
pause
