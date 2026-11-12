# Teslim: WhatsApp Sipariş Hattı

## Panel

- Adres: https://siparis-asistani-production.up.railway.app/panel
- Giriş: Türkçe giriş sayfası, yalnız şifre. İki şifre var: `MUSTERI_SIFRE` (müşteriye verilir) ve `PANEL_SIFRE` (yönetici; ek olarak deneme ucunu kullanabilir). Oturum 7 gün açık kalır, "Çıkış" ile kapanır; 15 dakikada 8 hatalı denemeden sonra o adres geçici olarak engellenir. Şifre değişince bütün oturumlar düşer.
- **Sekmeler:** Özet (bugün), Siparişler (tarih/durum/arama, durum değiştirme, Excel), Ürünler (ekle/düzenle/pasif, fiyat ve stok hücreden, Excel indir/yükle), Bayiler (ekle/düzenle/pasif, Excel), Mesaj metinleri (düzenle, varsayılana dön).
- **Firma bilgileri formu:** `kurulum_tamam=evet` yoksa panel açılınca kendiliğinden çıkar. Gönderim modu (onay/otomatik) aynı formda yalnız yöneticiye görünür.
- **Excel yükleme:** Dosyada tek hatalı satır varsa hiçbir şey kaydedilmez, hatalar satır numarasıyla gösterilir. Dosyada olmayan kayıtlara dokunulmaz.
- **Stok:** Onaylanan sipariş stoktan düşer, iptal edilen sipariş stoğa geri eklenir.
- Gösterdikleri: bugünkü siparişler, bekleyen onaylar, stokta olmayan talepler, bayi bazında
  toplam (bugün / bu ay), gönderilmeyi bekleyen mesajlar (Gönder / Gönderme), son hatalar.

## Müşteri özeti (5 satır)

1. **Ne yapar:** Bayilerin WhatsApp'tan serbest yazdığı siparişi okur, ürünleri listeyle eşleştirir, stok ve iskontoyu hesaplar, özeti bayiye "Onayla / İptal" düğmeleriyle onaylatır ve siparişi numaralı olarak tabloya yazar.
2. **Ne kazandırır:** Günde 25 sipariş ve sipariş başı 4 dakika (telefon + not + listeye giriş) varsayımıyla günde yaklaşık 80-90 dakika; mesajlar otomatik moddaysa daha fazla.
3. **Ne yapmaz:** Stoğu kendiliğinden düşmez, sesli mesaj ve fotoğraf okumaz, ödeme ve cari hesap takibi yapmaz, emin olmadığı ürünü tahmin etmez, size sormadan mesaj göndermez (onay modunda).
4. **Gün sonu:** Her akşam kaç sipariş geldiğini, hangi bayinin ne kadar aldığını, toplam tutarı ve en çok istenen ürünü özetler.
5. **Aylık maliyet:** Yaklaşık 5-10 $ (yoğun kullanımda 30-35 $) (Railway sunucu + veritabanı 5-8 $; Kapso ücretsiz paket ayda 2.000 mesaj (fazlası Pro 25 $); WhatsApp'ta bayinin başlattığı konuşmalara cevap ücretsiz, gün sonu raporu gibi şablon mesajlar ayda 1 $'ın altında).

## Çalıştırma ve durdurma

Proje klasöründe PowerShell'de:

| Komut | Ne yapar |
|---|---|
| `.\yonet.ps1 durum` | Sistem ayakta mı, veritabanı ve WhatsApp bağlı mı |
| `.\yonet.ps1 guncelle` | Testleri çalıştırır, geçerse kayıtlı değişiklikleri GitHub'a yükler; Railway kendiliğinden canlıya alır |
| `.\yonet.ps1 durdur` | Canlı sistemi durdurur (mesajlar işlenmez) |
| `.\yonet.ps1 baslat` | Durdurulan sistemi son sürümle yeniden açar |
| `.\yonet.ps1 yeniden` | Çalışan sistemi yeniden başlatır |
| `.\yonet.ps1 kayitlar` | Son 100 sunucu kaydı |
| `.\yonet.ps1 yerel` | Bilgisayarda çalıştırır: http://127.0.0.1:8077/panel |

## İkinci müşteriye taşıma (5 madde)

1. **Railway:** Yeni proje + Postgres aç, servisi `railway up` ile yükle; `yonet.ps1` içindeki proje kimliği ve adresi yeni projeninkiyle değiştir.
2. **WhatsApp (Kapso):** Kapso'da müşteri için bağlantı linki oluştur, müşteri Facebook ile girip kendi numarasını bağlasın (mevcut WhatsApp Business numarası korunabilir). Yeni numaranın kimliğini `KAPSO_PHONE_NUMBER_ID`'ye yaz, o numaraya `/webhook/kapso` adresini bağla. Anahtar ve numara aynı Kapso projesinde olmalı. Ardından `python araclar/sablon_olustur.py` ile gün sonu raporu ve sipariş bildirimi şablonlarını Meta onayına gönder (`... durum` ile onayı kontrol et); onaylanmazsa toptancı 24 saat yazmadığında bu bildirimler gitmez.
3. **Railway değişkenleri:** `DATABASE_URL=${{Postgres.DATABASE_URL}}`, `GONDERIM_YOLU=kapso`, `KAPSO_API_KEY`, `KAPSO_PHONE_NUMBER_ID`, `KAPSO_WEBHOOK_SECRET`, `YONETICI_TELEFON`. Örnek veri istenmiyorsa `ORNEK_VERI` boş kalır.
4. **Ayarlar sayfası:** Çalışma günleri/saatleri, icmal saati, toptancı telefonu ve gönderim modu (onay/otomatik) müşteriye göre.
5. **Gizli bilgiler ve veri:** Yeni `PANEL_SIFRE` ve `MUSTERI_SIFRE`; boş veritabanında mesaj metinleri ve ayarlar kendiliğinden yüklenir, müşteri ürün ve bayileri panelden ya da Excel ile girer; yeni `WHATSAPP_VERIFY_TOKEN`, `YONETICI_TELEFON`; Mesajlar sayfasında firma adı ve hitap dili.
