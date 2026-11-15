# Demo Planı

Tarih: 2026-11-05
Amaç: Müşteri adaylarının WhatsApp hesabı, şifre ya da kurulum gerekmeden, tarayıcıdan
sistemi denemesi. Asıl sistemle hiçbir şey paylaşılmaz.

## 1. Asıldan ayrılık (karışmama kuralları)

| Konu | Asıl sistem | Demo |
|---|---|---|
| Railway servisi | `siparis-asistani` | Aynı projede ayrı servis: `siparis-asistani-demo` (ücretsiz plan yeni proje açtırmadı) |
| Veritabanı | `Postgres` servisi | konteyner içi geçici SQLite dosyası (Railway'de veritabanı servisi yok) |
| WhatsApp | Kapso anahtarı ve numarası tanımlı | Hiçbir WhatsApp anahtarı tanımlı değil: kimseye mesaj gidemez |
| Adres | siparis-asistani-production.up.railway.app | siparis-asistani-demo-production.up.railway.app |
| Şifreler | Asıl yönetici ve müşteri şifreleri | Ayrı, herkese açık bir demo şifresi + ayrı yönetici şifresi |
| Kod | Aynı GitHub deposu, `main` | Aynı kod; demo özellikleri yalnız `DEMO_MODU=evet` iken açılır |

Asıl sistemde `DEMO_MODU` tanımlı olmadığı için demo sayfaları orada **404** verir.

## 2. Ziyaretçi ne görür

Tek sayfa (`/demo`):
- **Solda:** Kısa açıklama ve hazır deneme düğmeleri: kısaltmalı sipariş, yazım hatalı sipariş,
  belirsiz ürün, stokta olmayan ürün, kayıtsız numara.
- **Ortada:** WhatsApp'a benzeyen telefon ekranı. Ziyaretçi kendi siparişini de yazabilir,
  "onay", "iptal", rakam cevapları dahil. Cevaplar gerçek sistemin ürettiği cevaplardır.
- **Sağda:** Canlı mini panel: bugünkü siparişler, stokta olmayan talepler, son eklenen sipariş.
  Her mesajdan sonra yenilenir.
- **Altta:** "Tam paneli aç" bağlantısı ve herkese açık demo şifresi. Ziyaretçi ürün ekleyip
  fiyat değiştirerek sohbetin nasıl etkilendiğini görebilir.
- "Demoyu sıfırla" düğmesi: her şeyi örnek verilere döndürür.

## 3. Nasıl çalışır

- Her ziyaretçiye açılışta kendi "Demo Bayi" kaydı açılır (rastgele numara, %5 iskonto).
  Böylece aynı anda deneyen iki kişinin konuşmaları karışmaz. "Kayıtsız numara" denemesi ayrı,
  kayıtlı olmayan bir numarayla yapılır.
- Mesajlar asıl sistemle aynı sipariş motorundan geçer (`Asistan.mesaj_isle`). WhatsApp'a
  gönderim yoktur; cevap doğrudan sayfaya döner.
- Gün sonu raporu ve panel aynen çalışır; "Gönder" düğmesi demo olduğunu söyler.
- Firma adı "Akdeniz Gıda (Demo)", firma formu kapalı (kurulum tamamlanmış sayılır).

## 4. Güvenlik ve düzen

- Herkese açık uçlar yalnız demo modunda var.
- Sınırlar: IP başına 10 dakikada en fazla 60 mesaj ve 15 yeni oturum; mesaj en fazla 500
  karakter; sıfırlama dakikada en fazla bir kez.
- Her gece 04:00'te ve "Demoyu sıfırla" ile bütün veriler silinip örnek veriler yeniden yüklenir.
- Gerçek kişi verisi yok; bütün bayi ve ürünler kurgu.

## 5. İş adımları

1. Kod: `DEMO_MODU` ayarı, demo uçları (`/demo`, `/demo/oturum`, `/demo/mesaj`,
   `/demo/ozet`, `/demo/sifirla`), sıfırlama işlevi, gece sıfırlaması, hız sınırları.
2. Demo sayfası (Orkeflow turuncu-grafit, yeni amblem).
3. Otomatik testler: demo kapalıyken 404, oturum ve mesaj akışı, sıfırlama, hız sınırı,
   asıl sistemin davranışının değişmediği.
4. GitHub'a yükleme (asıl sistem de güncellenir ama demo uçları orada kapalı kalır, kontrol edilir).
5. Railway'de ayrı demo servisi (aynı proje, konteyner içi geçici SQLite dosyası) + aynı GitHub deposu,
   demo değişkenleri, kendi adresi. WhatsApp ve Kapso anahtarı tanımlanmaz.
6. Canlı demoda uçtan uca deneme ve ekran görüntüsüyle kontrol.

## 6. Maliyet

Demo servisi Railway kullanım hakkından yer; ayrı veritabanı servisi yoktur. Ücretsiz plan sınırı aşılırsa Hobby planı
(aylık 5 dolar) gerekir. WhatsApp ve Kapso maliyeti yok.
