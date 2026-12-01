@echo off
chcp 65001 >nul
title Market Manager
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "DEBUG=1"
set "MM_FORCE_HTTPS=0"

echo.
echo  ==================================================
echo    Market Manager  -  تشغيل المشروع
echo  ==================================================
echo.

rem ---------- 1) Python ----------
set "PY="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython

%PY% -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 goto :oldpython

echo  [1/4] Python:
%PY% --version

rem ---------- 2) use the setup already on the machine when it works ----------
set "VPY="
set "CHECK=import django, numpy, pandas, sklearn, PIL; from django import VERSION as V; import sys; sys.exit(0 if V>=(5,0) else 1)"

py -3 -c "%CHECK%" >nul 2>nul
if not errorlevel 1 set "VPY=py -3"
if not defined VPY (
    python -c "%CHECK%" >nul 2>nul
    if not errorlevel 1 set "VPY=python"
)
if defined VPY (
    echo  [2/4] مكتباتك المتسطبة جاهزة، هستخدمها على طول.
    goto :db
)

if exist ".venv\Scripts\python.exe" (
    .venv\Scripts\python.exe -c "%CHECK%" >nul 2>nul
    if not errorlevel 1 (
        echo  [2/4] هستخدم بيئة المشروع الموجودة.
        goto :db
    )
)

echo  [2/4] مكتبات المشروع مش موجودة على Python بتاعك، بجهز بيئة خاصة بالمشروع.
if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)
set "VPY=.venv\Scripts\python.exe"
%VPY% -c "%CHECK%" >nul 2>nul
if not errorlevel 1 goto :db
echo  [3/4] بنزّل المكتبات المطلوبة ... أول مرة بس، ممكن تاخد 3-5 دقايق
%VPY% -m pip install --upgrade pip --quiet --disable-pip-version-check
%VPY% -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :pipfail

:db
rem ---------- 3) database ----------
if not exist "db.sqlite3" (
    echo  [3/4] بجهز قاعدة البيانات والبيانات الأولية ...
    %VPY% manage.py migrate --noinput
    if errorlevel 1 goto :fail
    %VPY% manage.py seed_market_data
    if errorlevel 1 goto :fail
) else (
    %VPY% manage.py migrate --noinput >nul 2>nul
    echo  [3/4] قاعدة البيانات موجودة.
)

echo  بتأكد من كتالوج المنتجات (1000+ منتج) ...
%VPY% manage.py add_more_products --count 1000
if errorlevel 1 goto :fail

rem ---------- desktop icon (once) ----------
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Market Manager.lnk'; if(-not (Test-Path $d)){ $ws=New-Object -ComObject WScript.Shell; $s=$ws.CreateShortcut($d); $s.TargetPath='%~f0'; $s.WorkingDirectory='%~dp0'; if(Test-Path '%~dp0icon.ico'){ $s.IconLocation='%~dp0icon.ico' }; $s.Save(); Write-Host '  اتعملت أيقونة Market Manager على سطح المكتب.' }" 2>nul

rem ---------- already running? ----------
netstat -ano | findstr /C:":8000 " | findstr /C:"LISTENING" >nul 2>nul
if not errorlevel 1 (
    echo.
    echo  فيه حاجة شغالة بالفعل على البورت 8000. بفتح المتصفح عليها.
    echo  [Info] Port 8000 is already in use - opening the browser.
    start "" http://127.0.0.1:8000/
    timeout /t 2 >nul
    exit /b 0
)

echo.
echo  [4/4] جاهز. هفتح المتصفح على http://127.0.0.1:8000 خلال ثواني.
echo  الدخول: admin / admin1234
echo  عشان تقفل البرنامج: اقفل الشباك الأسود ده.
echo.
start "" /min cmd /c "ping -n 6 127.0.0.1 >nul & start "" http://127.0.0.1:8000/"
%VPY% manage.py runserver 127.0.0.1:8000

echo.
echo  السيرفر وقف. تقدر تقفل الشباك.
pause >nul
exit /b 0

:nopython
echo.
echo  [مشكلة] مش لاقي Python على الجهاز.
echo  نزّله من https://www.python.org/downloads/ واختار نسخة 3.12 أو 3.13
echo  ومهم جدا: علّم على "Add python.exe to PATH" في أول شاشة.
echo.
echo  [Problem] Python was not found. Install it from python.org (3.12 or 3.13)
echo  and tick "Add python.exe to PATH".
echo.
pause
exit /b 1

:oldpython
echo.
echo  [مشكلة] نسخة Python قديمة. المشروع محتاج 3.10 أو أحدث.
echo  سطّب 3.12 أو 3.13 من python.org وجرب تاني.
echo.
echo  [Problem] Your Python is older than 3.10. Install 3.12 or 3.13.
echo.
pause
exit /b 1

:pipfail
echo.
echo  [مشكلة] تنزيل المكتبات فشل.
echo  غالبا نسخة Python جديدة أوي. سطّب 3.12 أو 3.13 من python.org وجرب تاني.
echo  وابعتلي صورة الشاشة دي.
echo.
echo  [Problem] pip install failed. Likely a very new Python version.
echo  Install Python 3.12 or 3.13 and run again.
echo.
pause
exit /b 1

:fail
echo.
echo  [مشكلة] حصل خطأ في الخطوة اللي فوق.
echo  ابعتلي صورة الشاشة دي وأنا أحلها معاك.
echo.
echo  [Problem] A step above failed. Send a screenshot of this window.
echo.
pause
exit /b 1
