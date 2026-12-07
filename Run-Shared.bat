@echo off
if /I not "%~1"=="_run" (
    start "Market Manager Share" cmd /k ""%~f0" _run"
    exit /b
)
chcp 65001 >nul
title Market Manager - مشاركة أونلاين
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "MM_FORCE_HTTPS=0"

echo.
echo  ==================================================
echo    Market Manager  -  مشاركة أونلاين (لينك عام)
echo  ==================================================
echo.
echo  اللينك ده بيفتح المشروع لأي حد معاه اللينك من أي مكان.
echo  أي حد معاه اللينك هيشوف شاشة الدخول، فلازم كلمة مرور قوية.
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

echo  [1/6] Python:
%PY% --version

rem ---------- 2) المكتبات: نستخدم اللي عندك لو شغالة ----------
set "VPY="
set "CHECK=import django, numpy, pandas, sklearn, PIL; from django import VERSION as V; import sys; sys.exit(0 if V>=(5,0) else 1)"

py -3 -c "%CHECK%" >nul 2>nul
if not errorlevel 1 set "VPY=py -3"
if not defined VPY (
    python -c "%CHECK%" >nul 2>nul
    if not errorlevel 1 set "VPY=python"
)
if defined VPY (
    echo  [2/6] مكتباتك المتسطبة جاهزة، هستخدمها على طول.
    goto :db
)

if exist ".venv\Scripts\python.exe" (
    .venv\Scripts\python.exe -c "%CHECK%" >nul 2>nul
    if not errorlevel 1 (
        echo  [2/6] هستخدم بيئة المشروع الموجودة.
        set "VPY=.venv\Scripts\python.exe"
        goto :db
    )
)

echo  [2/6] بجهز بيئة خاصة بالمشروع وأنزّل المكتبات ... أول مرة بس، ممكن تاخد 3-5 دقايق
if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)
set "VPY=.venv\Scripts\python.exe"
%VPY% -m pip install --upgrade pip --quiet --disable-pip-version-check
%VPY% -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :pipfail

:db
rem ---------- 3) قاعدة البيانات + كتالوج المنتجات ----------
if not exist "db.sqlite3" (
    echo  [3/6] بجهز قاعدة البيانات والبيانات الأولية ...
    %VPY% manage.py migrate --noinput
    if errorlevel 1 goto :fail
    %VPY% manage.py seed_market_data
    if errorlevel 1 goto :fail
) else (
    %VPY% manage.py migrate --noinput >nul 2>nul
    echo  [3/6] قاعدة البيانات موجودة.
)
echo  بتأكد من كتالوج المنتجات (1000+ منتج) ...
%VPY% manage.py add_more_products --count 1000
if errorlevel 1 goto :fail

rem ---------- 4) أيقونة على سطح المكتب (مرة واحدة) ----------
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Market Manager - Share.lnk'; if(-not (Test-Path $d)){ $ws=New-Object -ComObject WScript.Shell; $s=$ws.CreateShortcut($d); $s.TargetPath='%~f0'; $s.WorkingDirectory='%~dp0'; if(Test-Path '%~dp0icon.ico'){ $s.IconLocation='%~dp0icon.ico' }; $s.Save(); Write-Host '  اتعملت أيقونة Market Manager - Share على سطح المكتب.' }" 2>nul

rem ---------- 5) كلمات المرور قبل فتح لينك عام ----------
echo.
set "ANS="
set /p "ANS=  [5/6] أغيّر كلمات المرور الافتراضية لكلمات قوية قبل المشاركة؟ [Y/n] "
if /I "%ANS%"=="n" goto :pwskip
if /I "%ANS%"=="no" goto :pwskip
echo.
%VPY% shared_access.py
if errorlevel 1 goto :pwfail
goto :pwdone

:pwskip
echo.
echo  تمام، هنشارك بكلمات المرور الحالية.
echo  [تحذير] لو لسه admin / admin1234، أي حد معاه اللينك يقدر يدخل كمدير.

:pwdone

rem ---------- 6) أداة المشاركة cloudflared ----------
if not exist "cloudflared.exe" (
    echo.
    echo  بنزّل أداة المشاركة cloudflared ... أول مرة بس، حوالي 40 ميجا
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $ProgressPreference='SilentlyContinue'; try { Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile 'cloudflared.exe' -UseBasicParsing } catch { exit 1 }"
)
if not exist "cloudflared.exe" goto :nocloudflared
set "CFSIZE=0"
for %%A in ("cloudflared.exe") do set "CFSIZE=%%~zA"
if %CFSIZE% LSS 5000000 (
    del "cloudflared.exe" >nul 2>nul
    goto :nocloudflared
)

rem ---------- السيرفر ----------
set "STARTED=0"
netstat -ano | findstr /C:":8000 " | findstr /C:"LISTENING" >nul 2>nul
if not errorlevel 1 (
    echo  [6/6] فيه سيرفر شغال بالفعل على البورت 8000، هستخدمه.
    goto :serverready
)

echo  [6/6] بشغّل السيرفر ...
start "Market Manager Server" /min cmd /c "%VPY% manage.py runserver 127.0.0.1:8000 --noreload"
set "STARTED=1"
set /a TRIES=0

:waitport
ping -n 2 127.0.0.1 >nul
netstat -ano | findstr /C:":8000 " | findstr /C:"LISTENING" >nul 2>nul
if not errorlevel 1 goto :serverready
set /a TRIES+=1
if %TRIES% LSS 45 goto :waitport
echo.
echo  [مشكلة] السيرفر ماشتغلش في الوقت المتوقع.
echo  [Problem] The server did not start in time.
pause
exit /b 1

:serverready

rem ---------- اللينك العام ----------
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run-Shared.ps1" -ServerUrl http://127.0.0.1:8000 -StartedServer %STARTED%
if errorlevel 1 goto :tunnelfail

echo.
echo  المشاركة اتقفلت. تقدر تقفل الشباك ده.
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
echo  [Problem] Your Python is older than 3.10. Install 3.12 or 3.13.
echo.
pause
exit /b 1

:pipfail
echo.
echo  [مشكلة] تنزيل المكتبات فشل.
echo  غالبا نسخة Python جديدة أوي. سطّب 3.12 أو 3.13 من python.org وجرب تاني.
echo  [Problem] pip install failed. Install Python 3.12 or 3.13 and run again.
echo.
pause
exit /b 1

:pwfail
echo.
echo  [مشكلة] تغيير كلمات المرور فشل، فمش هنفتح لينك عام بكلمات المرور الافتراضية.
echo  ابعتلي صورة الشاشة دي وأنا أحلها معاك.
echo  [Problem] Password rotation failed, so the public link was not opened.
echo.
pause
exit /b 1

:nocloudflared
echo.
echo  [مشكلة] تنزيل أداة المشاركة (cloudflared) فشل.
echo  اتأكد إن النت شغال وجرب تاني. لو عندك الملف cloudflared.exe
echo  حطه في فولدر المشروع جنب الملف ده وجرب تاني.
echo.
echo  [Problem] Could not download cloudflared.exe. Check your internet and retry,
echo  or put cloudflared.exe in this folder.
echo.
pause
exit /b 1

:tunnelfail
echo.
echo  [مشكلة] اللينك العام مفتحش.
echo  الأسباب الشائعة: النت قطع، أو الشبكة بتاعتك بتمنع cloudflared.
echo  جرّب تشغيل الملف تاني، ولو المشكلة كملت ابعتلي صورة الشاشة.
echo.
echo  [Problem] The public link could not be opened. Check your internet.
echo.
pause
exit /b 1

:fail
echo.
echo  [مشكلة] حصل خطأ في الخطوة اللي فوق.
echo  ابعتلي صورة الشاشة دي وأنا أحلها معاك.
echo  [Problem] A step above failed. Send a screenshot of this window.
echo.
pause
exit /b 1
