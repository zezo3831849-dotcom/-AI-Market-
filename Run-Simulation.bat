@echo off
chcp 65001 >nul
REM محاكاة اسبوع (او اكتر) على قاعدة بيانات منفصلة. مش بتلمس db.sqlite3
set MM_DB_PATH=%~dp0sim_demo.sqlite3
if exist "%MM_DB_PATH%" del "%MM_DB_PATH%"
python manage.py migrate -v0
set DAYS=%1
if "%DAYS%"=="" set DAYS=7
python manage.py simulate_period --days %DAYS% --seed 42
python manage.py simulation_report
echo.
echo النتائج في sim_results.json. لعرضها في البرنامج: set MM_DB_PATH=%~dp0sim_demo.sqlite3 ثم python manage.py runserver
pause
