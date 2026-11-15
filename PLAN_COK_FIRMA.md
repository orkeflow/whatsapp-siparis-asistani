# Çok Firmalı Yapı: Teknik Analiz ve Uygulama Planı

Durum: CANLI (2026-11-15). Tek Postgres, mevcut siparis-asistani servisi COK_FIRMA=evet; geçiş adımları TEK_VERITABANI_PLANI.md.

## 1. Durum ve canlıya geçiş kararı

Çok firmalı kod `cok-firma` dalında uygulanmıştır. Canlıya geçiş ayrı işlemdir; sırası `TEK_VERITABANI_PLANI.md` içindedir.

| Servis | Veritabanı | Geçiş kararı |
|---|---|---|
| `siparis-asistani` | Mevcut tek `Postgres` | Çok firmalı canlı servis olur. Eski deneme verisi yedeklenip insan tarafından temizlenir. |
| `siparis-asistani-demo` | Konteyner içi geçici SQLite dosyası | Tek firma modunda değişmeden kalır; Railway'de ayrı veritabanı servisi yoktur. |

## 2. Hedef mimari

Tek Orkeflow Kapso projesinde her müşterinin kendi numarası vardır. Mevcut `siparis-asistani` servisi `COK_FIRMA=evet` ile gelen `phone_number_id` değerinden firmayı bulur. `/giris` e-posta ve şifreyle açılır, `/panel` oturumdaki firmayı gösterir, `/yonetim` Orkeflow yönetimi içindir.

Bütün müşteriler mevcut tek `Postgres` veritabanını kullanır. `DATABASE_URL`, RLS'e tabi `siparis_uygulama` rolüdür; `DATABASE_ADMIN_URL` yalnız şema ve göç içindir. Yeni müşteri eklemek yönetim ekranında form doldurmaktır; yeni Railway projesi, servis veya veritabanı açılmaz. Telefon testleri aynı veritabanındaki "Orkeflow Test" firmasında yapılır. Demo kendi SQLite dosyasında kalır.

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
- Eski iki şifreli giriş, `COK_FIRMA` kapalıyken (demo ve yerel tek firma) aynen çalışır.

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
2. **WhatsApp bağlantı linki:** bugünkü `araclar/musteri_linki.py` mantığı ekrana taşınır (dönüş adresi mevcut çok firmalı servis).
3. **Numarayı bağla:** Kapso numara kimliği girilir (ya da Kapso'dan çekilir).
4. **Şifre sıfırla, kullanıcı ekle, firmayı durdur/aç** (silme yok; durdurulan firmanın mesajları işlenmez, verisi kalır).
5. **Panele geç.**

## 3. Demo korunur, deneme verisi temizlenir

- Geliştirme `cok-firma` dalındadır. Bu çalışma canlıya yükleme veya `main` ile birleştirme yapmaz.
- Mevcut `siparis-asistani` ve tek `Postgres` çok firmalı sisteme dönüşür. Eski deneme verisi önce `araclar/yedek_al.py` ile yedeklenir. İnsan tarafından çalıştırılan `araclar/veritabani_sifirla.py`, güncel yedek, birebir tablo/satır sayısı ve veritabanı adı onayı olmadan silmez.
- Demo değişmez: `DEMO_MODU=evet`, `COK_FIRMA` kapalı, konteyner içinde geçici SQLite dosyası. Tek firma `varsayilan` ile eski davranış sürer; eski testler geçmelidir.
- Yeni ayrı müşteri servisi veya Postgres açılmaz. Kapso deneme numarası aynı sistemde "Orkeflow Test" firmasına bağlanır.
- Canlıya geçiş ve geri dönüş sırası `TEK_VERITABANI_PLANI.md` içindedir.

## 4. Geliştirme ortamı

- Yerel uygulama testleri SQLite ile çalışır. Postgres testleri `TEST_PG_ADMIN_URL` varsa rastgele adlı geçici veritabanları açar ve sonunda siler; kalıcı yeni servis veya veritabanı kurulmaz.
- Yerel testler SQLite ile; RLS testleri bu geliştirme Postgres'ine karşı (`TEST_PG_ADMIN_URL` yoksa atlanır).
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
| 5 | Geçici Postgres veritabanlarında RLS, göç ve yedek provası | Test raporu |
| 6 | Kapso deneme numarasıyla telefon testi, güvenlik incelemesi | Test raporu |
| 7 | **Onayınla** canlı: mevcut servis + tek Postgres, yedekli temizlik, değişkenler, ilk firma | Canlı adres |

Tahmini süre: 1-6. fazlar 3-4 çalışma oturumu.

## 7. Açık sorular (senin kararın)

1. Deneme hattında bugün gerçek bir müşterinin verisi var mı? Varsa ilk firma olarak yeni sisteme taşınır.
2. Geçici şifre: yönetim ekranında bir kez gösterilsin, sen ilet (öneri) mi; yoksa sistem müşteriye kendisi e-posta mı atsın?
3. Bir firmada birden fazla kişi giriş yapacak mı (patron + personel)? Öneri: evet, aynı yetkiyle; rol ayrımı sonra.

## 8. Bilinen sınırlar ve sonraya kalanlar

- Tek bağlantı ve tek süreç: onlarca firmaya kadar yeter. Yük artınca bağlantı havuzu eklenir.
- Kapso ücretsiz paketi ayda 2.000 mesaj, bütün firmalar toplamı. Birkaç müşteriden sonra Pro paket gerekir.
- Firmaya göre faturalama ve kullanım raporu bu planın dışında.
