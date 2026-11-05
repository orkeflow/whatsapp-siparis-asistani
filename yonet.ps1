# Sipariş asistanını tek komutla yönet.
#   .\yonet.ps1 guncelle   -> testleri çalıştırır, kayıtlı değişiklikleri GitHub'a yükler; Railway kendiliğinden canlıya alır
#   .\yonet.ps1 durdur     -> canlıdaki sistemi durdurur (mesaj alınmaz)
#   .\yonet.ps1 baslat     -> durdurulan sistemi yeniden başlatır
#   .\yonet.ps1 yeniden    -> çalışırken yeniden başlatır
#   .\yonet.ps1 durum      -> sistem ayakta mı, WhatsApp bağlı mı
#   .\yonet.ps1 kayitlar   -> son sunucu kayıtları
#   .\yonet.ps1 yerel      -> bilgisayarda çalıştırır (http://127.0.0.1:8077/panel)
param([Parameter(Mandatory = $true)][ValidateSet("guncelle", "durdur", "baslat", "yeniden", "durum", "kayitlar", "yerel")][string]$islem)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$PROJE = "b6432d0f-00fb-47c9-a724-2c5c02dd3819"
$SERVIS = "siparis-asistani"
$ADRES = "https://siparis-asistani-production.up.railway.app"
$master = Join-Path $PSScriptRoot "..\..\_knowledge\credentials\master.env"
$env:RAILWAY_API_TOKEN = ((Get-Content $master | Where-Object { $_ -match '^RAILWAY_TOKEN=' }) -replace '^RAILWAY_TOKEN=', '').Trim()
$ortak = @("-p", $PROJE, "-e", "production", "-s", $SERVIS)

switch ($islem) {
    "guncelle" {
        .\.venv\Scripts\python -m pytest -q -p no:warnings; if ($LASTEXITCODE -ne 0) { throw "Testler geçmedi, yüklenmedi." }
        if (git status --porcelain) { throw "Kaydedilmemiş değişiklik var. Önce git commit ile kaydedin." }
        git push origin main; if ($LASTEXITCODE -ne 0) { throw "GitHub'a yüklenemedi." }
        "GitHub'a yüklendi. Railway 1-2 dakika içinde canlıya alır."
    }
    "durdur"   { railway down @ortak -y }
    "baslat"   { railway redeploy @ortak -y }
    "yeniden"  { railway restart @ortak -y }
    "durum"    { Invoke-RestMethod "$ADRES/saglik" | Format-List }
    "kayitlar" { railway logs @ortak --lines 100 }
    "yerel"    { .\.venv\Scripts\python -m uvicorn app.main:app --port 8077 }
}
