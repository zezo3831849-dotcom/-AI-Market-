@echo off
chcp 65001 >nul
REM مدير 75%
set MM_DB_PATH=%~dp0sim_a75.sqlite3
if exist "%MM_DB_PATH%" del "%MM_DB_PATH%"
python manage.py migrate -v0
set DAYS=%1
if "%DAYS%"=="" set DAYS=7
python manage.py simulate_period --days %DAYS% --seed 42 --policy a75
python manage.py simulation_report
pause
