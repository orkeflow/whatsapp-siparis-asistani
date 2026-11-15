# Çok Firmalı Yapı: Teknik Analiz ve Uygulama Planı

Durum: ONAY BEKLİYOR (2026-11-15). Onaydan önce hiçbir kod, veritabanı ya da Railway değişikliği yapılmadı.

## 1. Bugünkü durum (incelendi)

**Railway projesi `whatsapp-siparis-asistani` (production ortamı):**

| Servis | Kaynak | Veritabanı | Görevi |
|---|---|---|---|
| `siparis-asistani` | GitHub `orkeflow/whatsapp-siparis-asistani`, `main` | `Postgres` | Deneme hattı (Kapso deneme numarası, telefon testleri) |
| `siparis-asistani-demo` | aynı depo, aynı `main` | `Postgres-vCq9` | Herkese açık demo (`DEMO_MODU=evet`, WhatsApp yok, her gece 04:00 sıfırlanır) |

İki servis de `main`'e her yüklemede kendiliğinden yeniden kurulur. **Risk:** `main`'e giden her değişiklik demo ve denemeyi de aynı anda değiştirir.

**Kod tek firmaya göre yazılmış:**

- `app/main.py` açılışta tek `depo`, tek `katalog`, tek `asistan`, tek `postaci`, tek `oturum` kurar. Her istek bunları kullanır.
- `app/depo.py` tabloları kendisi oluşturur (`CREATE TABLE IF NOT EXISTS`), göç sistemi yok. Hiçbir tabloda firma sütunu yok. Anahtarlar tek firmalık: `urunler.kod`, `bayiler.telefon`, `konusmalar.telefon`, `ayarlar.anahtar`, `mesaj_metinleri.anahtar`, `muhasebe_baglantilari.program` birincil anahtar; `siparisler.siparis_no` ve `sepet_hash` tekil.
- Tek bağlantı (pg8000), `RLock` ile sıralı; her komuttan sonra `commit`.
- `app/oturum.py`: yalnız iki şifre (`PANEL_SIFRE` = yönetici, `MUSTERI_SIFRE` = müşteri). Kullanıcı ve e-posta kavramı yok. Çerez anahtarı şifrelerden türetiliyor.
- `app/katalog.py`: tek önbellek (60 sn).
- `app/mesajlasma.py`: gönderici tek `KAPSO_PHONE_NUMBER_ID` ile kurulur. Gelen Kapso olayında `phone_number_id` alanı geliyor (`tests/test_akis.py:163` örneği) ama kullanılmıyor; mesaj yalnız gönderen telefona göre işleniyor.
- Zamanlayıcı: her dakika tek `icmal_kontrol`.
- Taslak kimlikleri (`taslaklar.id`) ve "Detayı göster" düğmesi (`detay:{id}`) global sayı. Çok firmada başka firmanın taslağına erişim açığı olur; kapatılmalı.
- Testler SQLite bellek içi veritabanıyla çalışıyor (54+ test).

## 2. Hedef mimari

```
                         ┌───────────────────────────────┐
 Kapso (tek Orkeflow     │  siparis-asistani-musteriler  │   tek Railway servisi
 projesi, her müşterinin │  (aynı depo, COK_FIRMA=evet)  │   bütün gerçek müşteriler
 kendi numarası) ───────▶│  /webhook/kapso               │
   phone_number_id ile   │  phone_number_id → firma_id   │
   firma bulunur         │  /giris  e-posta + şifre      │
                         │  /panel  (oturumdaki firma)   │
                         │  /yonetim/firmalar (Orkeflow) │
                         └──────────────┬────────────────┘
                                        │ rol: siparis_uygulama (RLS'e tabi)
                                        ▼
                         ┌───────────────────────────────┐
                         │  Postgres-musteriler          │
                         │  her tabloda firma_id + RLS   │
                         └───────────────────────────────┘
 Demo ve deneme servisleri olduğu gibi kalır (kendi veritabanlarıyla).
```

Yeni müşteri eklemek: yönetim sayfasında form doldurmak. Yeni servis, yeni veritabanı yok.

### 2.1 Veritabanı

Yeni tablolar (RLS dışında, yalnız sunucu kodu okur/yazar):

```sql
firmalar (
  id              TEXT PRIMARY KEY,          -- kısa ad: 'akdeniz-gida' (değişmez)
  ad              TEXT NOT NULL,
  durum           TEXT NOT NULL DEFAULT 'aktif',   -- aktif | durduruldu
  kapso_numara_id TEXT UNIQUE,               -- gelen mesajı firmaya bağlar
  kapso_musteri_id TEXT,                     -- Kapso bağlantı linki için
  olusturuldu     TIMESTAMPTZ NOT NULL DEFAULT now()
)
kullanicilar (
  id              BIGSERIAL PRIMARY KEY,
  firma_id        TEXT REFERENCES firmalar(id),     -- Orkeflow yöneticisinde NULL
  eposta          TEXT NOT NULL UNIQUE,             -- küçük harfe çevrilmiş
  sifre_ozeti     TEXT NOT NULL,                    -- scrypt (Python standart kütüphanesi)
  rol             TEXT NOT NULL,                    -- orkeflow | firma
  sifre_degismeli BOOLEAN NOT NULL DEFAULT true,    -- geçici şifre
  oturum_surumu   INTEGER NOT NULL DEFAULT 1,       -- şifre değişince eski çerezler düşer
  aktif           BOOLEAN NOT NULL DEFAULT true,
  son_giris       TIMESTAMPTZ
)
sema_surumu (surum INTEGER PRIMARY KEY, uygulandi TIMESTAMPTZ)   -- göç kaydı
```

Var olan 11 tablonun hepsine `firma_id TEXT NOT NULL REFERENCES firmalar(id)`. Anahtarlar firmaya göre:

| Tablo | Eski | Yeni |
|---|---|---|
| urunler | PK(kod) | PK(firma_id, kod) |
| bayiler | PK(telefon) | PK(firma_id, telefon). Aynı bayi iki toptancıya yazabilir |
| konusmalar | PK(telefon) | PK(firma_id, telefon) |
| ayarlar, mesaj_metinleri | PK(anahtar) | PK(firma_id, anahtar) |
| muhasebe_baglantilari | PK(program) | PK(firma_id, program) |
| siparisler | UNIQUE(siparis_no), UNIQUE(sepet_hash) | UNIQUE(firma_id, siparis_no), UNIQUE(firma_id, sepet_hash) |
| islenen_mesajlar | PK(mesaj_id) | PK(firma_id, mesaj_id) |
| taslaklar, islem_log, stok_yok_talepler | id | id + firma_id, indeks (firma_id, ...) |

`islem_log` için `firma_id` boş olabilir (sunucu açılışı gibi sistem kayıtları); politika boş kayıtları firmaya göstermez.
Bütün sorgu indeksleri `firma_id` ile başlar (`siparisler (firma_id, gun)` gibi).

### 2.2 Row Level Security (iki kat koruma)

1. **Uygulama katı:** `Depo` artık firmaya bağlı bir nesne (`depo.firma("akdeniz-gida")`). Her SQL `WHERE firma_id = ?` içerir, her INSERT `firma_id` yazar. Firma seçilmeden veri sorgusu çalışmaz (hata verir).
2. **Veritabanı katı:** her tabloda

```sql
ALTER TABLE urunler ENABLE ROW LEVEL SECURITY;
ALTER TABLE urunler FORCE ROW LEVEL SECURITY;
CREATE POLICY firma_izolasyonu ON urunler
  USING (firma_id = current_setting('app.firma_id', true))
  WITH CHECK (firma_id = current_setting('app.firma_id', true));
```

Önemli ayrıntılar:

- Railway'in verdiği `postgres` kullanıcısı süper kullanıcıdır, RLS'i **atlar**. Uygulama bu yüzden ayrı bir rolle bağlanır: `siparis_uygulama` (`NOSUPERUSER NOBYPASSRLS`, tabloların sahibi değil, yalnız SELECT/INSERT/UPDATE/DELETE). Tablo oluşturma ve göç yalnız yönetici bağlantısıyla (`DATABASE_ADMIN_URL`) yapılır.
- Her işlem başında `SELECT set_config('app.firma_id', ?, true)` (yalnız o işlem için geçerli). Bağlantı tek ve kilitli olduğu için değer başka isteğe sızmaz; işlem bitince kendiliğinden silinir.
- `app.firma_id` ayarlanmamışsa politika hiç satır döndürmez (güvenli varsayılan).
- `firmalar` ve `kullanicilar` girişten önce okunmak zorunda (e-postadan firmayı bulmak, gelen numaradan firmayı bulmak). Bu iki tablo RLS dışında kalır, uygulama rolünün bunlarda silme yetkisi olmaz.
- SQLite (yerel testler) RLS desteklemez: uygulama katı orada test edilir, RLS ayrı Postgres testleriyle test edilir.

### 2.3 Giriş ve yetki

- Giriş sayfası: e-posta + şifre. Şifre `hashlib.scrypt` ile özetlenir (yeni kütüphane gerekmez).
- Yeni firma açılınca sistem 14 karakterlik rastgele **geçici şifre** üretir, yönetim ekranında **bir kez** gösterir. İlk girişte müşteri yeni şifre belirlemeden panele geçemez.
- Çerez: `{kullanici_id, firma_id, rol, oturum_surumu, bitis}`, yeni `OTURUM_ANAHTARI` ile imzalı. Her istekte kullanıcı aktif mi, firma aktif mi, sürüm tutuyor mu kontrol edilir (şifre sıfırlama ya da firma durdurma anında oturumu düşürür).
- `firma_id` **yalnız çerezden** gelir; adres ya da formdan gelen firma bilgisine güvenilmez.
- Orkeflow yöneticisi: "Firmalar" sayfası + "bu firmanın paneline geç" (çereze o firma yazılır, üst şeritte "X firmasının panelindesiniz" uyarısı). Bugünkü yönetici yetkileri (gönderim modu, deneme ucu) yalnız bu rolde.
- Deneme sınırı IP'ye ek olarak e-postaya göre de uygulanır.
- Eski iki şifreli giriş, `COK_FIRMA` kapalıyken (demo ve deneme) aynen çalışır.

### 2.4 Çalışma zamanı

- `firma_baglami(firma_id)` → o firmanın `Depo` görünümü, `Katalog` (önbellek firmaya göre), `Asistan`, `Postaci`. Sözlükte saklanır, firma değişikliğinde yenilenir.
- Webhook: Kapso olayındaki `phone_number_id` (Meta yolunda `value.metadata.phone_number_id`) → `firmalar.kapso_numara_id` → firma. Bilinmeyen numara loglanır ve yöneticiye bildirilir, işlenmez.
- Gönderim: tek `KAPSO_API_KEY` (tek Orkeflow Kapso projesi), numara kimliği firmadan gelir.
- Panel uçları: `panel_yetki` artık `(rol, firma_id)` döner; her uç o firmanın bağlamını kullanır. Taslak ve sipariş uçları kayıt bu firmaya ait değilse 404 döner.
- "Detayı göster" düğmesi: taslak yalnız aynı firmada ve kendi alıcısına açılır.
- Zamanlayıcı: her dakika aktif firmaları dolaşır, her firmanın kendi icmal saatine bakar. Bir firmanın hatası diğerlerini durdurmaz.
- Hata bildirimleri Orkeflow numarasına firma adıyla gider.
- OpenAI: ortak anahtar, harcama `islem_log`'da firmaya göre ayrılır (ileride faturalama için).
- Onaylı WhatsApp şablonları (gün sonu raporu, sipariş bildirimi) her müşterinin kendi WhatsApp hesabında ayrı onaylanır: yeni firma açılınca şablon onaya gönderme adımı yönetim ekranından tetiklenir.

### 2.5 Yönetim ekranı (yalnız Orkeflow)

Firmalar listesi (ad, durum, numara bağlı mı, bugünkü sipariş, son mesaj) ve:

1. **Yeni firma:** ad, kısa ad, yetkili e-postası → firma + kullanıcı + varsayılan mesaj metinleri ve ayarlar oluşur, geçici şifre bir kez gösterilir.
2. **WhatsApp bağlantı linki:** bugünkü `araclar/musteri_linki.py` mantığı ekrana taşınır (dönüş adresi yeni servis).
3. **Numarayı bağla:** Kapso numara kimliği girilir (ya da Kapso'dan çekilir).
4. **Şifre sıfırla, kullanıcı ekle, firmayı durdur/aç** (silme yok; durdurulan firmanın mesajları işlenmez, verisi kalır).
5. **Panele geç.**

## 3. Demo ve denemeyi korumak

- Bütün geliştirme ayrı dalda (`cok-firma`) yapılır. `main`'e onaysız birleştirme yok, bu sürede demo ve deneme hiç etkilenmez.
- Kod iki modda çalışır: `COK_FIRMA=evet` (yeni servis) ve kapalı (bugünkü davranış). Kapalı modda tek firma `varsayilan` olarak çalışır; bugünkü 54+ test hiç değişmeden geçmek zorunda.
- Yayına alırken iki seçenek (öneri: A):
  - **A.** Demo ve deneme servislerinin kaynağını önce `main`'in bugünkü halinden açılan `tek-firma` dalına sabitle. Böylece birleştirme onları hiç etkilemez. Sonra ayrıca, yedek alınarak taşınırlar.
  - **B.** Birleştirmede onlar da yeni koda geçer, açılışta veritabanlarına `firma_id` sütunu `varsayilan` değeriyle eklenir (yalnız ekleme, silme yok). Önce yedek şart.
- Yedek: Docker kullanılmadan, Python ile bütün tabloları JSON'a döken `araclar/yedek_al.py` ve geri yükleme denemesi.

## 4. Geliştirme ortamı

- Railway'de boş bir `gelistirme` ortamı: yalnız yeni servis + kendi Postgres'i, `cok-firma` dalını izler. Demo ve denemeye dokunmaz. Tahmini maliyet: test süresince ayda 3-5 $, iş bitince kapatılabilir.
- Yerel testler SQLite ile; RLS testleri bu geliştirme Postgres'ine karşı (`TEST_PG_URL` yoksa atlanır).
- Kapso deneme numarası geliştirme ortamına bağlanarak gerçek telefon testi.

## 5. Test planı

**Uygulama katı (SQLite, her `pytest`):**

- İki firma (A, B), aynı ürün kodu ve aynı bayi telefonu ikisinde de var.
- A ile giriş → bütün panel GET uçları dolaşılır, yanıtta B'nin hiçbir verisi yok (otomatik tarama testi: yeni uç eklenirse de kapsar).
- A oturumuyla B'nin sipariş no'su, taslak id'si, ürün kodu üzerinde her değiştirme ucu → 404, B'nin verisi değişmemiş.
- A'nın numarasına gelen mesaj yalnız A'da sipariş açar; aynı bayi B'ye yazınca B'nin fiyat/iskontosu kullanılır.
- Sipariş numaraları firmaya göre ayrı sayar (ikisinde de SP-...-001).
- Detay düğmesi: A'nın taslak id'si B numarasından istenirse reddedilir.
- Geçici şifre: ilk girişte şifre değiştirme zorunlu; şifre sıfırlanınca eski çerez düşer; durdurulan firma giremez ve mesajı işlenmez.
- Firma kullanıcısı yönetim uçlarına 403 alır; çerezdeki `firma_id` değiştirilirse imza tutmaz.
- `COK_FIRMA` kapalı: bugünkü bütün testler aynen geçer.

**Veritabanı katı (Postgres, geliştirme ortamı):**

- `app.firma_id` boşken her tablo 0 satır.
- A ayarlıyken B'nin satırları görünmez, güncellenmez, silinmez; B adına INSERT reddedilir.
- Uygulama rolünün süper kullanıcı olmadığı ve RLS'i atlamadığı doğrulanır (`rolsuper`, `rolbypassrls` false).
- Her tabloda RLS açık ve `FORCE` olduğu kataloğdan kontrol edilir (yeni tablo eklenip unutulursa test kırılır).

**Göç testleri:**

- Bugünkü şemanın dolu bir kopyası (deneme verisinin yedeği) geliştirme veritabanına yüklenir, göç çalıştırılır: satır sayıları aynı, bütün eski satırlar `varsayilan` firmada, eski testler bu veriyle geçer.
- Göç iki kez çalışınca bir şey bozulmaz.

**Güvenlik incelemesi:** bitince değişikliklerin tamamı ayrı bir güvenlik incelemesinden geçer.

## 6. Uygulama sırası

| Faz | İş | Çıktı |
|---|---|---|
| 0 | `cok-firma` dalı, yedek alma aracı, deneme verisinin yedeği | Geri dönüş garantisi |
| 1 | Şema + göç sistemi, `Depo` firmaya bağlı, SQLite izolasyon testleri | Eski testler + yeni testler yeşil |
| 2 | Giriş: kullanıcılar, e-posta/şifre, geçici şifre, şifre değiştirme sayfası | Giriş testleri |
| 3 | Firma bağlamı, webhook yönlendirme, gönderim, zamanlayıcı | Uçtan uca iki firmalı test |
| 4 | Yönetim ekranı (firmalar, link, şifre, panele geç) | Panel görünümü bugünkü tasarımla |
| 5 | Railway `gelistirme` ortamı, RLS + uygulama rolü, Postgres testleri, göç provası | Senin deneyeceğin adres |
| 6 | Kapso deneme numarasıyla telefon testi, güvenlik incelemesi | Test raporu |
| 7 | **Onayınla** canlı: yeni servis + Postgres, değişkenler, göç, ilk firma | Canlı adres |

Tahmini süre: 1-6. fazlar 3-4 çalışma oturumu.

## 7. Açık sorular (senin kararın)

1. Deneme hattında bugün gerçek bir müşterinin verisi var mı? Varsa ilk firma olarak yeni sisteme taşınır.
2. Geçici şifre: yönetim ekranında bir kez gösterilsin, sen ilet (öneri) mi; yoksa sistem müşteriye kendisi e-posta mı atsın?
3. Bir firmada birden fazla kişi giriş yapacak mı (patron + personel)? Öneri: evet, aynı yetkiyle; rol ayrımı sonra.

## 8. Bilinen sınırlar ve sonraya kalanlar

- Tek bağlantı ve tek süreç: onlarca firmaya kadar yeter. Yük artınca bağlantı havuzu eklenir.
- Kapso ücretsiz paketi ayda 2.000 mesaj, bütün firmalar toplamı. Birkaç müşteriden sonra Pro paket gerekir.
- Firmaya göre faturalama ve kullanım raporu bu planın dışında.
