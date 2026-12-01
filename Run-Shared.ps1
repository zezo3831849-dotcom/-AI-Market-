param(
    [string]$ServerUrl = 'http://127.0.0.1:8000',
    [int]$StartedServer = 0,
    [string]$LogPath = ''
)

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if ([string]::IsNullOrWhiteSpace($LogPath)) { $LogPath = Join-Path $env:TEMP 'mm-tunnel.log' }
$OutPath = $LogPath + '.out'

foreach ($f in @($LogPath, $OutPath)) {
    if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue }
}

$cf = Join-Path $root 'cloudflared.exe'
if (-not (Test-Path $cf)) {
    Write-Host ''
    Write-Host '  [مشكلة] ملف cloudflared.exe مش موجود. شغّل Run-Shared.bat تاني.'
    Write-Host '  [Problem] cloudflared.exe is missing. Run Run-Shared.bat again.'
    Write-Host ''
    Read-Host '  اضغط Enter للخروج'
    exit 1
}

Write-Host '  بفتح اللينك العام ... ممكن ياخد من 10 لـ 30 ثانية.'
Write-Host ''

$proc = Start-Process -FilePath $cf -ArgumentList @('tunnel', '--url', $ServerUrl, '--no-autoupdate') -WindowStyle Hidden -RedirectStandardOutput $OutPath -RedirectStandardError $LogPath -PassThru

$url = ''
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 1000
    $text = ''
    if (Test-Path $LogPath) { $text = Get-Content -Path $LogPath -Raw -ErrorAction SilentlyContinue }
    if ($text) {
        $m = [regex]::Match($text, 'https://[a-z0-9-]+\.trycloudflare\.com')
        if ($m.Success) { $url = $m.Value; break }
    }
    if ($proc.HasExited) { break }
}

if ($url -eq '') {
    Write-Host '  [مشكلة] مقدرتش أطلع اللينك.'
    Write-Host '  [Problem] Could not get the public link.'
    if (Test-Path $LogPath) {
        Write-Host ''
        Write-Host '  آخر رسائل الأداة:'
        Get-Content -Path $LogPath -Tail 12 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host ('    ' + $_) }
    }
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    try { & taskkill.exe /IM cloudflared.exe /F 2>$null | Out-Null } catch { }
    if ($StartedServer -eq 1) {
        try { & taskkill.exe /FI 'WINDOWTITLE eq Market Manager Server' /F 2>$null | Out-Null } catch { }
    }
    Write-Host ''
    Read-Host '  اضغط Enter للخروج'
    exit 1
}

try { Set-Clipboard -Value $url } catch { try { $url | clip.exe } catch { } }

Write-Host ''
Write-Host '  ===================================================='
Write-Host '    اللينك اللي تبعته للشخص اللي هيدخل معاك:'
Write-Host ''
Write-Host ('    ' + $url)
Write-Host ''
Write-Host '  ===================================================='
Write-Host '  (اللينك اتنسخ، تقدر تلصقه على طول)'
Write-Host ''

$reachable = $false
for ($j = 0; $j -lt 6; $j++) {
    try {
        $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 15
        if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400) { $reachable = $true; break }
    } catch { }
    Start-Sleep -Seconds 3
}

if ($reachable) {
    Write-Host '  اللينك شغال ومفتوح من الإنترنت.'
} else {
    Write-Host '  [ملاحظة] اللينك لسه مش مفتوح من بره. استنى دقيقة وجرب تفتحه بنفسك.'
}

Write-Host ''
Write-Host '  ازاي تستخدمه:'
Write-Host '   - ابعت اللينك + اسم المستخدم وكلمة المرور للشخص في رسالة خاصة.'
Write-Host '   - سيب الشباك ده مفتوح طول ما فيه حد داخل. لو قفلته، المشاركة بتقف.'
Write-Host '   - اللينك بيتغير كل مرة تشغّل فيها، فابعته من جديد كل مرة.'
Write-Host '   - كلمات المرور الجديدة في ملف SHARED-PASSWORDS.txt في فولدر المشروع.'
Write-Host ''
Write-Host '  عشان تقفل المشاركة: اضغط Enter هنا.'
Write-Host ''
Read-Host '  (اضغط Enter)' | Out-Null

if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
try { & taskkill.exe /IM cloudflared.exe /F 2>$null | Out-Null } catch { }
if ($StartedServer -eq 1) {
    try { & taskkill.exe /FI 'WINDOWTITLE eq Market Manager Server' /F 2>$null | Out-Null } catch { }
}

Write-Host ''
Write-Host '  اتقفلت المشاركة والسيرفر.'
exit 0
