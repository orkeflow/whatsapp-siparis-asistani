# Süper yönetici, deneme/abonelik ve müşterinin WhatsApp düğmesi

Dal: `super-admin`. `main`'e birleştirilmedi, canlıya çıkmadı.

## Önceden var olan (dokunulmadı, üstüne kuruldu)

- Tek Postgres, `firma_id` + RLS ile çok firma (`COK_FIRMA=evet`). `company_id` adına geçilmedi: ad değişikliği bütün sorguları ve RLS politikalarını bozardı.
- `/giris`, `/panel`, `/yonetim`; firma açınca firma + varsayılan ayar/mesajlar + geçici şifreli yetkili hesabı birlikte açılıyordu.
- Kapso bağlantı linki yalnız yöneticide vardı; numara firmaya elle bağlanıyordu.

## Eksikler ve yapılanlar

| Eksik | Yapılan |
|---|---|
| `/admin` yoktu | `/admin` = yönetim ekranı; `/yonetim` aynen çalışır |
| Deneme/abonelik yoktu | `firmalar.plan` ('deneme' / 'aktif' / 'suresiz'), `deneme_bitis`, `abonelik_bitis`. Yeni firma 14 gün deneme. Süre okunurken hesaplanır |
| Süre bitince ne olacağı | Gelen mesaj 200 ile kabul, `islem_log` "abonelik_pasif", cevap yok. Panel açılır, yazma istekleri 403 + bant. Veri silinmez |
| Yöneticide süre yönetimi | Firma satırında kalan gün, "+14 gün deneme", "Aboneliği başlat (bitiş tarihi)", "Süresiz yap" (`POST /yonetim/firmalar/{id}/abonelik`) |
| İki aşamalı doğrulama yoktu | Yalnız `orkeflow` rolü. RFC 6238 TOTP, standart kütüphane. Gizli anahtar `SIFRELEME_ANAHTARI` ile şifreli (`kullanicilar.iki_asama_gizli`). İlk girişte kurulum, 10 tek kullanımlık kurtarma kodu (yalnız özetleri saklanır). Aynı kod iki kez geçmez. Hatalı kod giriş kilidine sayılır. Kodsuz `/admin`, `/yonetim/*`, `/panel`, "panele geç", `/sifre` açılmaz |
| Müşteri numarasını kendi bağlayamıyordu | Panelde "WhatsApp numaramı bağla" → Kapso kurulum sayfası yeni sekmede. Dönüşte (`/baglandi`) ve "Bağlantıyı kontrol et" ile numara kendiliğinden eşlenir |
| Yeni numaraya mesaj gelmezdi | Kapso'da proje webhook'u mesaj taşımaz, numara başına webhook gerekir. Eşleşmede önce numaraya deneme hattındakiyle aynı ayarda webhook kurulur (v2, `whatsapp.message.received`, aynı adres ve gizli anahtar), sonra numara firmaya yazılır |

Eşleme kuralları: firmanın Kapso müşteri kaydında tam bir numara olmalı ve başka firmaya bağlı olmamalı. Sıfır ya da birden çok numara, başka firmanın numarası, webhook hatası durumlarında hiçbir şey yazılmaz. Numarası bağlı firmada (test firması dahil) link üretilmez; müşteri numarayı değiştiremez. Firma her zaman oturumdan gelir. Firma başına dakikada en çok 3 link.

Test firması `orkeflow-test`: her zaman süresiz sayılır (plan alanı ne olursa olsun), abonelik işlemi 409, müşteri linki 409, eşlemede numarası değişmez. Numarası `597907523413541` bu değişikliklerin hiçbirinde yazılmaz.

## 2026-11-16 sonrası: doğrulama kodu kapalı

Kullanıcı telefona doğrulama uygulaması kurmak istemedi. Kod `IKI_ASAMA` ayarına bağlandı, varsayılan kapalı:
yönetici yalnız e-posta + şifreyle girer (hatalı denemede 15 dakikalık kilit sürer). Railway'de `IKI_ASAMA=evet`
yapılırsa yukarıdaki doğrulama hiçbir kod değişikliği olmadan yeniden açılır.

## Şema farkı (sürüm 2 → 3, yalnız ekleme)

```sql
ALTER TABLE firmalar ADD COLUMN plan TEXT;
ALTER TABLE firmalar ADD COLUMN deneme_bitis TEXT;
ALTER TABLE firmalar ADD COLUMN abonelik_bitis TEXT;
ALTER TABLE firmalar ADD COLUMN whatsapp_numara TEXT;
ALTER TABLE kullanicilar ADD COLUMN iki_asama_gizli TEXT;
ALTER TABLE kullanicilar ADD COLUMN iki_asama_acik INTEGER NOT NULL DEFAULT 0;
ALTER TABLE kullanicilar ADD COLUMN iki_asama_son_adim INTEGER;
ALTER TABLE kullanicilar ADD COLUMN kurtarma_kodlari TEXT;
UPDATE firmalar SET plan = 'suresiz' WHERE plan IS NULL;   -- bugünkü bütün firmalar süresiz
INSERT INTO sema_surumu (surum, uygulandi) VALUES (3, ...);
```

Uygulama açılırken `DATABASE_ADMIN_URL` ile kendiliğinden çalışır (`app/depo.py: _goc_2_3`), tek işlemde: biri hata verirse hiçbiri kalmaz. Uygulama rolünün tablo yetkileri tablo düzeyinde olduğu için yeni sütunlar ek yetki istemez. RLS politikalarına dokunulmaz.

## Geri dönüş

- Kod: Railway'de önceki dağıtıma dönmek ya da `main`'de birleştirmeyi geri almak yeter. Eski kod yeni sütunları okumaz, onlardan etkilenmez (`SELECT *` fazladan alanı yok sayar).
- Veri: yeni sütunlar silinmez, gerek yok. Sorun çıkarsa yedekten geri yükleme yolu `yonet.ps1 yedek` ile alınan dosyadır.
- Yönetici telefonunu ve kurtarma kodlarını kaybederse: veritabanında o kullanıcıda `iki_asama_acik = 0, iki_asama_gizli = NULL` yapılır, sonraki girişte kurulum yeniden açılır.

## Canlıya alma sırası (her adım ayrı onayla)

1. **Yedek:** `.\yonet.ps1 yedek`. Yedek dosyasının açıldığı ve firma/kullanıcı/sipariş sayılarının canlıyla tuttuğu kontrol edilir.
2. **Postgres provası (isteğe bağlı, onay ister):** `TEST_PG_ADMIN_URL` ile RLS ve göç testleri. Testler aynı sunucuda geçici veritabanı açıp siler, asıl tablolara dokunmaz.
3. **Birleştirme ve gönderim:** `super-admin` → `main`, `.\yonet.ps1 guncelle`. Railway kendiliğinden kurar, açılışta göç çalışır.
4. **Kontrol:** `/saglik`; deneme hattına telefondan bir mesaj (Orkeflow Test cevap vermeli); yönetici girişinde doğrulama uygulaması kurulumu ve kurtarma kodlarının saklanması.

Railway değişkeni eklemek gerekmez: `SIFRELEME_ANAHTARI`, `KAPSO_API_KEY`, `KAPSO_WEBHOOK_SECRET`, `PANEL_ADRESI` canlıda tanımlı.

## Bilinen sınırlar

- Kapso dönüş adresine eklediği parametreler belgelerde yazmıyor; eşleme bu yüzden parametreye değil Kapso müşteri kaydına dayanır.
- Yöneticinin elle numara bağlama aracı webhook kurmaz (eski davranış). Yeni firmalarda "Numarayı otomatik eşle" kullanılmalı.
