# WhatsApp → Telegram geçişi (2026-12-07)

Kullanıcı kararı: ürün WhatsApp yerine Telegram'la çalışır, yeni adı **Tezgah Yazılı Sipariş**. WhatsApp silinmedi, kenarda.

## Ne değişti
- Şema 8: `firmalar.kanal` (`telegram` varsayılan; Kapso numarası bağlı firmalar göçte `whatsapp` kaldı),
  `telegram_bot_adi`, `telegram_bot_gizli` (şifreli anahtar), `telegram_anahtar` (webhook adresi); yeni tablo `telegram_baglar` (RLS'li).
- `app/telegram.py`: gönderici, düğmeler, gelen güncelleme, bot kurulumu. `baglam.py` firmanın kanalına göre göndericiyi seçer.
- `main.py`: `/webhook/telegram/{anahtar}`, `/yonetim/firmalar/{id}/telegram`, `/telegram/kaldir`, `/kanal`, `/panel/kanal`.
- Panel: "Telegram botunuz" kutusu (bot bağlantısı, botu başlatan bayi sayısı, bayilere gönderilecek hazır mesaj),
  bayi listesinde "Telegram" sütunu. Yönetim: bot penceresi, WhatsApp "Eski kanal" altında.
- Teknisyen: botun mesaj adresinde hata, rapor alıcısının botu başlatmaması, "botu başlatmadı" diye bekleyen mesajlar.
- /demo Telegram görünümünde.

## Yeni firmaya bot kurmak
1. Telegram'da @BotFather → `/newbot` → ad: "<Firma> Sipariş", kullanıcı adı `_bot` ile biter.
2. `/yonetim` → firma kartı → **Telegram Botu Bağla** → anahtarı yapıştır.
3. Firma paneli → "Bayilere gönderilecek mesajı kopyala" → firma bayilerine iletir. Rapor numarasının sahibi de botu başlatır.

## WhatsApp'ı bir firma için geri açmak
`/yonetim` → firma kartı → "Eski kanal: WhatsApp (kenarda)" → **WhatsApp'a geç**, sonra **WhatsApp Bağlantısını Yönet** ile
numarayı bağla. Kapso numarası bağlamak kanalı kendiliğinden `whatsapp` yapar. Telegram'a dönmek: aynı yerden **Telegram'a geç**.
