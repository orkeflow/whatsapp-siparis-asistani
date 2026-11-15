# Tek Veritabanı: Canlıya Geçiş Planı

Tarih: 2026-11-15. Durum: CANLI (2026-11-15, commit 485d39d). Deneme verisi `yedekler/son_deneme_2026-11-15.json` yedeğinden sonra silindi; "Orkeflow Test" firması açıldı, Kapso deneme numarası ona bağlandı, eski deneme ürün/bayi/ayarları bu firmaya taşındı. Açık kalan: sunucudaki boş `orkeflow_test` veritabanının silinmesi (kullanıcı onayı bekliyor), telefon testi.
Bağlı belge: `PLAN_COK_FIRMA.md` (çok firmalı yapının teknik tasarımı; kodu `cok-firma` dalında hazır).

## 1. Kullanıcının isteği

- Railway'de WhatsApp Sipariş Asistanı için **tek bir veritabanı**. Bütün müşteriler aynı veritabanında, her kayıt `firma_id` ile ayrılır. Müşteri başına veritabanı ya da servis yok.
- Demo ve deneme hesaplarından hangisinin silineceği bana bırakıldı.

## 2. Bugünkü durum (2026-11-15 incelendi)

Railway projesi `whatsapp-siparis-asistani` (b6432d0f), ortam `production`:

| Servis | Kaynak | Veri | Görevi |
|---|---|---|---|
| `Postgres` (ae346aa6) | postgres-ssl:18, 500 MB disk | Railway'deki **tek** veritabanı | Deneme hattının verisi |
| `siparis-asistani` (7c50968f) | GitHub `main` | `DATABASE_URL=${{Postgres.DATABASE_URL}}` | Deneme hattı: Kapso deneme numarası, telefon testleri, tek firma modu, iki ortak şifre |
| `siparis-asistani-demo` (615d9bb6) | GitHub `main` | `DATABASE_URL=sqlite:///demo.db` (konteyner içi, geçici) | Herkese açık demo, WhatsApp yok, her gece 04:00 sıfırlanır |

- Demonun eski ayrı veritabanı (`Postgres-vCq9`) artık yok. Demo kendi içinde geçici bir dosya kullanıyor; Railway'de veritabanı servisi değil.
- Çok firmalı kod `cok-firma` dalında (d56bf3c, e7ad0c9, e833d52): `firma_id`'li şema, kayıpsız göç, RLS, e-posta ile giriş, `/yonetim` ekranı. `main`'e birleşmedi, canlıda değil.
- Ana dizinde kaydedilmemiş iki değişiklik var: `.gitignore` (`yedekler/`) ve `araclar/yedek_al.py`.
- Gerçek müşteri yok: Postgres'teki veri yalnız deneme numarasıyla yapılan testlerden.

## 3. Karar: ne silinir, ne kalır

| | Karar | Neden |
|---|---|---|
| **Deneme hattı** | **Silinir.** Tek firmalı deneme kurulumu ve Postgres'teki bütün test verisi (yedek alındıktan sonra) silinir. `siparis-asistani` servisi ve `Postgres` artık tek, çok firmalı canlı sistemdir. | Test verisi gerçek değil; tek veritabanına taşınırsa "varsayilan" adlı sahte bir firma olarak kalırdı. Temiz başlangıç daha güvenli. |
| **Demo** | **Kalır**, dokunulmaz. Railway'de veritabanı yok, her gece kendini siler, gerçek veri tutmaz. | Demo linki satış maillerinde (ikinci mail) müşteri adaylarına gidiyor. Silinirse o linkler kırılır. |
| **Telefon testleri** | Kapso deneme numarası tek veritabanında **"Orkeflow Test"** adlı normal bir firma olarak bağlanır. | Yeni özellikleri gerçek müşteriye gitmeden telefonla deneyebilmek için. Ayrı veritabanı ya da servis değil, sadece bir firma kaydı. |

Sonuç: Railway'de **1 veritabanı** (`Postgres`), **1 canlı servis** (`siparis-asistani`, çok firmalı), **1 demo servisi** (veritabanısız). Yeni servis ya da veritabanı açılmaz (ücretsiz plan sınırı da buna izin vermiyor).

## 4. Hedef yapı

```
 Kapso (tek Orkeflow projesi)          siparis-asistani  (COK_FIRMA=evet)
 her müşterinin kendi numarası  ────▶  /webhook/kapso  phone_number_id → firma
 + Orkeflow Test (deneme numarası)     /giris e-posta + şifre, /panel, /yonetim
                                                │  DATABASE_URL: siparis_uygulama (RLS'e tabi)
                                                │  DATABASE_ADMIN_URL: postgres (yalnız şema/göç)
                                                ▼
                                       Postgres (tek veritabanı)
                                       firmalar, kullanicilar + her tabloda firma_id + RLS

 siparis-asistani-demo (DEMO_MODU=evet, tek firma, konteyner içi geçici dosya)  ← değişmez
```

Yeni müşteri = `/yonetim` ekranında form. Yeni servis, yeni veritabanı yok.

## 5. Kim ne yapar

- **Codex:** yalnız kod ve belge (Faz 2). Railway'e, canlı veritabanına, `main`'e dokunmaz; yükleme yapmaz.
- **Claude (bu oturum):** yedek, veritabanı testleri, Railway ayarları, temizlik, birleştirme ve canlı kontroller (Faz 1, 3, 4, 5).
- **Kullanıcı:** canlıya geçiş onayı ("canlıya al, onaylıyorum") ve telefon testinde deneme numarasına mesaj atmak.

## 6. Fazlar

### Faz 0: Hazırlık (Claude)
1. `cok-firma` dalında `araclar/yedek_al.py` ve `.gitignore` değişikliği kaydedilir (temiz çalışma alanı).
2. Codex için rocket-fuel motoru indirilir (`git clone ... ~/rocket-fuel-skill`), Codex girişi kontrol edilir.

### Faz 1: Yedek ve prova (Claude, canlıya dokunmaz)
1. Postgres'in dış adresi (TCP vekil adresi + kullanıcı bilgileri) Railway GraphQL ile okunur, ekrana ya da dosyaya yazılmaz.
2. `python araclar/yedek_al.py al <url> yedekler/deneme_2026-11-15.json`: tablo ve satır sayıları not edilir.
3. Geri yükleme provası: aynı sunucuda geçici `yedek_prova_<ek>` veritabanı açılır, yedek yüklenir, satır sayıları karşılaştırılır, geçici veritabanı silinir.
4. RLS ve göç testleri: `TEST_PG_ADMIN_URL` aynı sunucuyu gösterir. Test kendi geçici veritabanlarını (`rls_test_*`, `goc_test_*`) ve geçici rolünü açıp siler; asıl veritabanının tablolarına dokunmaz. Gerçek müşteri olmadığı için bu bir kerelik kabul edilir; canlı müşteri geldikten sonra bu testler canlı sunucuda koşulmaz.
5. Tam `pytest` yeşil.

### Faz 2: Kodun son hali (Codex, `cok-firma` dalında)
Ayrıntı `TEK_VERITABANI_PROMPTU.md` içinde. Özet:
1. `araclar/veritabani_sifirla.py`: asıl veritabanındaki bütün tabloları siler. Kilitler: yalnız `--yedek <dosya>` verilmiş ve o dosyadaki tablo/satır sayıları **şu anki** veritabanıyla birebir tutuyorsa, ve `--onay <veritabanı adı>` doğru yazılmışsa çalışır. Silmeden önce ne silineceğini sayılarla yazar. Uygulama rolünü (`siparis_uygulama`) de kaldırır ki açılışta yeni şifreyle kurulsun.
2. `yonet.ps1 yedek`: Railway'den Postgres dış adresini okuyup `yedekler/yedek_<tarih-saat>.json` yazar.
3. Testler: kilit mantığı (yanlış yedek, eksik ya da yanlış onay, eski yedek → hiçbir şey silinmez) veritabanısız birim testi olarak her `pytest`'te; yedek alma/geri yükleme ve gerçek silme `TEST_PG_ADMIN_URL` varken geçici bir veritabanında.
4. Belgeler: `.env.example` çok firmalı değişkenler; `TESLIM.md` "İkinci müşteriye taşıma" yerine "Yeni müşteri ekleme (tek veritabanı)"; `README.md` mimari; `PLAN_COK_FIRMA.md` durum satırı ve 3. bölüm (deneme silindi, demo kalır); `DEMO_PLAN.md` veritabanı satırı (artık konteyner içi geçici dosya).
5. Tek firmalı mod (demo) aynen çalışmaya devam eder: bütün eski testler değişmeden geçer.

Claude, Codex'in işini satır satır inceler, testleri kendisi koşar, uymayan yeri Codex'e geri gönderir.

### Faz 3: Canlıya geçiş (Claude, **yalnız kullanıcı onayıyla**)
Sıra önemli; her adımdan sonra kontrol:
1. Son yedek (`yonet.ps1 yedek`) ve geri dönüş için şu anki deploy kimlikleri not edilir.
2. Yeni değerler üretilir ve `master.env`'e yazılır: `SIPARIS_ASISTANI_UYGULAMA_DB_SIFRE` (32+ karakter), `SIPARIS_ASISTANI_OTURUM_ANAHTARI` (48 karakter).
3. `siparis-asistani` değişkenleri (yeniden kurmadan, `skipDeploys`):
   - `COK_FIRMA=evet`
   - `DATABASE_ADMIN_URL=${{Postgres.DATABASE_URL}}`
   - `DATABASE_URL=postgresql://siparis_uygulama:<sifre>@${{Postgres.PGHOST}}:${{Postgres.PGPORT}}/${{Postgres.PGDATABASE}}`
   - `YONETICI_EPOSTA=<kullanıcının e-postası>` (ilk açılışta `PANEL_SIFRE` ile Orkeflow yönetici hesabı açılır)
   - `OTURUM_ANAHTARI=<üretilen>`, `PANEL_ADRESI=https://siparis-asistani-production.up.railway.app`
   - `KAPSO_PHONE_NUMBER_ID` artık firmadan gelir; değişken kalır ama kullanılmaz. `MUSTERI_SIFRE` kaldırılır.
4. `veritabani_sifirla.py` ile deneme verisi silinir (yedek kilidiyle).
5. `cok-firma` → `main` birleştirilir, `yonet.ps1 guncelle` (testler + yükleme). İki servis de yeniden kurulur.
6. Kontroller:
   - Canlı: `/saglik` ayakta; günlüklerde RLS doğrulaması geçti; `/giris` e-posta ile açılıyor; `/yonetim` görünüyor.
   - Veritabanında: `siparis_uygulama` süper kullanıcı değil, RLS'i atlamıyor; her veri tablosunda RLS açık ve zorunlu.
   - Demo: `/demo` açılıyor, örnek bir sipariş mesajı cevap veriyor (tek firma modu bozulmadı).

**Geri dönüş:** değişkenler eski haline (`COK_FIRMA` silinir, `DATABASE_URL=${{Postgres.DATABASE_URL}}`), önceki deploy yeniden kurulur, boşaltılmış veritabanına `yedek_al.py yukle` ile deneme verisi geri yüklenir.

### Faz 4: İlk firma ve telefon testi (Claude + kullanıcı)
1. `/yonetim` → "Orkeflow Test" firması, kullanıcının e-postasıyla; Kapso deneme numarası (597907523413541) bu firmaya bağlanır.
2. Firma bilgileri, birkaç ürün ve kullanıcının numarası bayi olarak girilir.
3. Kullanıcı deneme numarasına sipariş yazar: sipariş yalnız Orkeflow Test'te görünür, onay düğmeleri çalışır, stok düşer.
4. İzolasyon kontrolü: geçici ikinci firma "Izolasyon Kontrol" açılır, aynı ürün kodu ve bayi telefonu girilir; birinin paneli diğerinin hiçbir kaydını göstermez. Sonra bu firma durdurulur.

### Faz 5: Kapanış (Claude)
- `PLAN_COK_FIRMA.md` ve bu plan "CANLI" olarak işaretlenir.
- Hafıza notları güncellenir (tek veritabanı, deneme silindi, demo kaldı, yeni değişkenler).
- `cok-firma` dalı silinir.

## 7. Riskler ve önlemler

| Risk | Önlem |
|---|---|
| Birleştirme demoyu bozar | Demo tek firma modunda kalır, eski testler bunu kapsar; canlıda `/demo` kontrolü; bozulursa önceki deploy geri kurulur. |
| Temizlik yanlış veritabanını siler | Sıfırlama aracı yalnız yedekle birebir tutan veritabanında ve adı elle yazılınca çalışır. |
| Uygulama RLS'i atlayan kullanıcıyla bağlanır | Açılışta `rls_dogrula()` bunu kontrol eder, tutmazsa sistem açılmaz. |
| Webhook bilinmeyen numaradan gelir | İşlenmez, günlüğe yazılır, yöneticiye bildirilir. |
| Oturum anahtarı ya da uygulama şifresi kaybolur | `master.env`'e yazılır. |
| Kapso ücretsiz paketi (ayda 2.000 mesaj) bütün firmalarda ortak | Birkaç müşteriden sonra Pro paket. Bu planın dışında. |

## 8. Kullanıcıdan beklenen

1. Bu planı onaylamak.
2. Faz 3 için: "canlıya al, onaylıyorum".
3. Faz 4'te deneme numarasına bir sipariş mesajı atmak.
