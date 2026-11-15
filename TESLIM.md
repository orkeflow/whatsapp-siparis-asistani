# Teslim: WhatsApp Sipariş Hattı

## Panel

- Adres: https://siparis-asistani-production.up.railway.app/panel
- Giriş: Çok firmalı sistemde `/giris` sayfasında e-posta ve şifre kullanılır. Yeni kullanıcı ilk girişte geçici şifresini değiştirir. Orkeflow yöneticisi `/yonetim` ekranından firmaları yönetir; müşteri kendi firmasının panelini görür. Şifre sıfırlama ve firma durdurma ilgili oturumları kapatır. Demo tek firma modunda mevcut şifreli girişini korur.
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
| `.\yonet.ps1 yedek` | Railway Postgres yedeğini tablo satır sayılarıyla `yedekler/` klasörüne alır |
| `.\yonet.ps1 yerel` | Bilgisayarda çalıştırır: http://127.0.0.1:8077/panel |

## Yeni müşteri ekleme (tek veritabanı)

Her müşteri aynı Railway projesini, `siparis-asistani` servisini ve tek `Postgres` veritabanını kullanır. Müşteri başına yeni Railway projesi, servis veya veritabanı açılmaz. Kayıtlar `firma_id` ve RLS ile ayrılır.

1. **Yeni firma:** Orkeflow hesabıyla `/yonetim` ekranına gir, firma adı, kısa ad ve yetkili e-postasıyla firma oluştur. Geçici şifreyle ilk girişte yeni şifre belirlenir.
2. **Kapso bağlantı linki:** Yönetim ekranından bağlantı linki oluştur. Müşteri Facebook ile kendi WhatsApp numarasını bağlasın.
3. **Numarayı bağla:** Kapso numara kimliğini yönetim ekranında bu firmaya bağla. Webhook ortak `/webhook/kapso` adresidir; gelen numara kimliği firmayı belirler.
4. **Firma ayarları:** Firmanın paneline geç; çalışma günleri/saatleri, icmal saati, toptancı telefonu ve gönderim modunu düzenle. Ürünler ve bayiler panelden veya Excel ile girilir.
5. **WhatsApp şablonları:** Firmanın WhatsApp hesabında gün sonu raporu ve sipariş bildirimi şablonlarını onaya gönder, durumunu kontrol et. Onay yoksa 24 saat dışında bu bildirimler gönderilemez.

Canlıya geçişte eski deneme verisi yedeklenip insan tarafından sıfırlama aracıyla temizlenir. Telefon denemeleri aynı veritabanındaki "Orkeflow Test" firmasıyla yapılır. Demo kendi geçici SQLite dosyasında değişmeden kalır. Geçiş sırası `TEK_VERITABANI_PLANI.md` içindedir.
