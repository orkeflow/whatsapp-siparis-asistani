# Sipariş asistanını tek komutla yönet.
#   .\yonet.ps1 guncelle   -> testleri çalıştırır, kayıtlı değişiklikleri GitHub'a yükler; Railway kendiliğinden canlıya alır
#   .\yonet.ps1 durdur     -> canlıdaki sistemi durdurur (mesaj alınmaz)
#   .\yonet.ps1 baslat     -> durdurulan sistemi yeniden başlatır
#   .\yonet.ps1 yeniden    -> çalışırken yeniden başlatır
#   .\yonet.ps1 durum      -> sistem ayakta mı, WhatsApp bağlı mı
#   .\yonet.ps1 kayitlar   -> son sunucu kayıtları
#   .\yonet.ps1 yedek      -> Postgres yedeğini yedekler klasörüne alır
#   .\yonet.ps1 yerel      -> bilgisayarda çalıştırır (http://127.0.0.1:8077/panel)
param([Parameter(Mandatory = $true)][ValidateSet("guncelle", "durdur", "baslat", "yeniden", "durum", "kayitlar", "yerel", "yedek")][string]$islem)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$PROJE = "b6432d0f-00fb-47c9-a724-2c5c02dd3819"
$SERVIS = "tezgah-yazili-siparis"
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
    "yedek" {
        $sorgu = @{ query = 'query { variables(projectId: "b6432d0f-00fb-47c9-a724-2c5c02dd3819", environmentId: "044a8b67-7642-4772-a284-e1f50029639f", serviceId: "ae346aa6-acaa-4a37-982b-933ef736357b") }' } | ConvertTo-Json
        try {
            $yanit = Invoke-RestMethod -Uri "https://backboard.railway.com/graphql/v2" -Method Post -ContentType "application/json" -Headers @{ Authorization = "Bearer $env:RAILWAY_API_TOKEN" } -Body $sorgu
        } catch { throw "Railway değişkenleri okunamadı." }
        if ($yanit.errors) { throw "Railway değişken sorgusu başarısız." }
        $degiskenler = $yanit.data.variables
        foreach ($ad in @("PGUSER", "PGPASSWORD", "RAILWAY_TCP_PROXY_DOMAIN", "RAILWAY_TCP_PROXY_PORT", "PGDATABASE")) {
            if (-not $degiskenler.$ad) { throw "Postgres değişkeni eksik: $ad" }
        }
        $kullanici = [Uri]::EscapeDataString($degiskenler.PGUSER)
        $sifre = [Uri]::EscapeDataString($degiskenler.PGPASSWORD)
        $veritabani = [Uri]::EscapeDataString($degiskenler.PGDATABASE)
        $url = "postgresql://${kullanici}:${sifre}@$($degiskenler.RAILWAY_TCP_PROXY_DOMAIN):$($degiskenler.RAILWAY_TCP_PROXY_PORT)/${veritabani}"
        $cikti = Join-Path "yedekler" ("yedek_" + (Get-Date -Format "yyyyMMdd-HHmm") + ".json")
        if (Test-Path -LiteralPath $cikti) { throw "Bu dakikaya ait yedek zaten var: $cikti" }
        New-Item -ItemType Directory -Path "yedekler" -Force | Out-Null
        try {
            $sonuc = & .\.venv\Scripts\python araclar\yedek_al.py al $url $cikti 2>&1
            if ($LASTEXITCODE -ne 0) { throw "Yedek alınamadı." }
            $sayilar = ($sonuc -join "`n") | ConvertFrom-Json
            $sayilar.PSObject.Properties | ForEach-Object { "$($_.Name): $($_.Value) satır" }
            "Yedek dosyası: $cikti"
        } catch { throw "Yedek alınamadı; bağlantıyı ve dosya izinlerini kontrol edin." }
        finally { $url = $null; $sifre = $null; $degiskenler = $null; $yanit = $null; $sonuc = $null }
    }
    "yerel"    { .\.venv\Scripts\python -m uvicorn app.main:app --port 8077 }
}
