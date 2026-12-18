@echo off
rem RaceCoach - centrala (panel instruktora) dla sieci lokalnej. Uruchom dwuklikiem.
rem Parametry przekazywane dalej, np.: START-Admin.bat -AcServer "C:\RaceCoachServer"
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\admin-start.ps1" %*
echo.
pause
