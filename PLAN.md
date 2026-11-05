# WhatsApp Sipariş Hattı: Kurulum Planı

Tarih: 2026-11-05
Durum: **Çekirdek yazıldı ve yerelde test edildi. Dış bağlantılar kullanıcıyı bekliyor.**

## Mimari değişikliği (2026-11-05, kullanıcı kararı)

Google Sheet ve Composio tamamen kaldırıldı. Ürünler, bayiler, mesaj metinleri, ayarlar ve siparişler
Railway Postgres'te; müşteri hepsini panelden (Excel içe/dışa aktarma dahil) yönetir. Onaylanan
sipariş stoktan düşer, iptal stoğu geri ekler. 34 otomatik test; canlıda doğrulandı.
Aşağıdaki ilerleme tablosundaki Google Sheet/Composio notları tarihsel.

## İlerleme (2026-11-05)

| Faz | Durum |
|---|---|
| 0 Sorular | Bitti (Bölüm 12) |
| 1 Klasör, paketler, .env, README, railway.json | Bitti. Railway CLI kuruldu. |
| 2 Bağlantı testi | Railway + Postgres OK (yeni çalışma alanı anahtarı; CLI `link/whoami` reddediyor ama `up -p -e -s` çalışıyor). Google Sheet: Composio Connect (ck_ anahtar, MCP kapısı) ile bağlı, tablo 1uxXaiiavhmYSCNa08UUYloPfwuwWhQO-dl9zq5iZoWo; canlı okuma + sipariş satırı yazma doğrulandı. Google OAuth yolu (araclar/google_kur.py) yedek; o istemcide kullanıcı test kullanıcısı değildi. WhatsApp: **Kapso** sandbox (phone_number_id 597907523413541, proje Whatsapp_Siparis_Hatti) + webhook /webhook/kapso; uçtan uca doğrulandı 2026-11-05 (gelen mesaj → özet taslağı → panelden gönder → ONAY → SP-261105-006 → Sheet). |
| 3-13 Akış (ürün, bayi, okuma, soru, stok, özet, onay, kayıt, icmal, mesai dışı, tek dosya, log/hata) | Bitti, 14 otomatik test geçti (SQLite ile) |
| 14 5 senaryo | Bitti: yerel + canlı veritabanı (SP-261105-001..004, mesai dışı notlu) |
| 15 Panel | Bitti (yerelde açıldı, şifre korumalı) |
| 16 Canlıya alma | Bitti: https://siparis-asistani-production.up.railway.app (servis 7c50968f). WhatsApp webhook bağlantısı Meta bekliyor |
| 17 Teslim belgeleri | TESLIM.md + yonet.ps1 yazıldı |

Teknik kararlar (uygulamada):
- Gönderim varsayılan **Meta doğrudan**; Composio isteğe bağlı yol (`GONDERIM_YOLU=composio`).
  Composio'daki araç argüman adları gerçek anahtarla doğrulanmadı.
- Postgres sürücüsü pg8000, SQL soru işareti biçiminde; yerel test SQLite.
- Stok siparişle otomatik düşmez (müşteri Sheet'i günceller), README'de sınır olarak yazıldı.

## 1. Hedef

Bayiler telefonla aramak yerine WhatsApp'tan serbest metinle sipariş yazar.
Sistem mesajı okur, ürünleri eşleştirir, stok ve iskonto hesaplar, özet gönderir,
bayi "onay" yazınca siparişi tabloya numaralı olarak kaydeder. Gün sonunda toptancıya
icmal hazırlanır. Müşteri (toptancı) tek sayfalık panelden her şeyi görür.

## 2. Mevcut durum (kontrol edildi)

| Konu | Durum |
|---|---|
| Proje klasörü | Boş. Sıfırdan kurulacak. |
| Railway projesi | `whatsapp-siparis-asistani` var, içinde yalnız **Postgres** servisi var (production). Tabloların içi henüz kontrol edilmedi. |
| Railway CLI | Bilgisayarda kurulu değil. Faz 1'de kurulacak (`npm i -g @railway/cli`). |
| master.env | `RAILWAY_TOKEN`, `COMPOSIO_API_KEY` (ck_ ile başlıyor), `GOOGLE_CLIENT_ID/SECRET`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` dolu. |
| Python / Node | Python 3.12.5, Node 25 var. |
| Windows kısıtı | Bilgisayar psycopg DLL'ini engelliyor: Postgres sürücüsü olarak **pg8000** kullanılacak. Docker yok. |

### Bilinen riskler (önceki denemelerden)

1. **Composio WhatsApp, Meta Cloud API üzerinden çalışır.** Bir Meta işletme hesabı ve
   WhatsApp numarası (`phone_number_id`) şart. Composio gelen mesajı **dinleyemiyor**;
   gelen mesaj için Meta'nın webhook'u doğrudan Railway'deki sunucumuza bağlanmalı.
2. master.env'deki `ck_` ile başlayan Composio anahtarı v3 REST API'de **401** verdi.
   Composio panelinden yeni bir proje API anahtarı (`ak_...`) gerekebilir.
3. Kullanıcının kendi şirketi yok; Meta işletme doğrulaması müşterinin (toptancının)
   şirketi üzerinden yapılmalı. Test için Meta'nın ücretsiz **test numarası** kullanılabilir
   (5 alıcı numarasına kadar).

## 3. Kullanıcıya sorulacak 5 soru (Faz 0)

1. **WhatsApp numarası:** Meta geliştirici hesabında bir WhatsApp test numarası açık mı,
   yoksa birlikte mi açalım? (Gelen mesajı okumak için şart.)
2. **Taslak kuralı:** Bayiye giden cevaplar (özet, soru, "kayıtlı değilsiniz") otomatik mi
   gitsin, yoksa panelde taslak olarak bekleyip insan onayıyla mı? Gün sonu icmali
   toptancıya otomatik mi gitsin, taslak mı kalsın?
3. **Veri yeri:** Ürün listesi, bayi listesi ve mesaj metinleri Google Sheet'te mi dursun
   (müşteri kendisi düzenler), yoksa Railway veritabanında mı? Öneri aşağıda.
4. **Numaralar ve saat:** Test mesajı hangi numaraya gitsin? İcmal hangi numaraya gitsin?
   Çalışma saatleri ve icmal saati kaç? (Öneri: hafta içi 08:30-18:00, icmal 18:30.)
5. **Gerçek liste var mı:** Elinde gerçek ürün ve bayi listesi var mı, yoksa gerçekçi bir
   örnek liste (30 ürün, 6 bayi) mi hazırlayayım?

## 4. Önerilen yapı (teknik kararlar)

```
Bayi WhatsApp ──▶ Meta Cloud API ──webhook──▶ Railway: FastAPI sunucu
                                                  │
                     ┌────────────────────────────┼─────────────────────────┐
                     ▼                            ▼                         ▼
          Google Sheet (müşteri düzenler)   Railway Postgres          Composio
          - Urunler                         - konusmalar (durum)      - WhatsApp mesaj
          - Bayiler                         - siparisler              gönderme
          - Mesajlar                        - islenen_mesajlar        - Google Sheets
          - Siparisler (kopya)              - log                     okuma/yazma
                                            - taslaklar
                                                  │
                                                  ▼
                                           Panel (tek sayfa, aynı sunucu)
```

- **Dil / çatı:** Python 3.12 + FastAPI + Uvicorn. Sabit sürümlü `requirements.txt`.
- **Veritabanı:** Railway'deki mevcut Postgres. Sürücü `pg8000`.
- **Kaynak gerçeği:** Sipariş, durum, log ve mükerrer kontrolü Postgres'te (hızlı, güvenli).
  Ürün/bayi/mesaj metinleri Google Sheet'te (müşteri kendisi günceller, sistem 5 dakikada
  bir önbelleğe alır). Onaylanan sipariş Sheet'teki "Siparisler" sayfasına da yazılır.
  Kullanıcı Sheet istemezse tümü Postgres'e taşınır, düzenleme panelden yapılır.
- **Metin okuma:** Önce kurallı ayrıştırıcı (miktar + birim + ürün adı) ve `rapidfuzz` ile
  eş anlamlı + yazım hatası eşleştirme. Skor eşiğin altındaysa veya iki ürün yakınsa
  **tahmin yok**, numaralı seçenek sorulur. Dağınık mesajlar için Claude (Haiku 4.5) yalnız
  satırlara bölmek için yardımcı; ürün kararı her zaman listeden verilir.
- **Zamanlayıcı:** APScheduler (sunucu içinde): gün sonu icmali, Sheet önbellek yenileme.
- **Saat dilimi:** Europe/Istanbul.

## 5. Veri modeli

### Google Sheet sayfaları
- **Urunler:** kod, ad, birim (koli/adet/kg/kasa), fiyat, stok, es_anlamlilar (virgüllü), alternatif_kod, aktif
- **Bayiler:** telefon (905xxxxxxxxx), bayi_adi, iskonto_orani (%), aktif
- **Mesajlar:** anahtar, metin (ör. `kayitsiz`, `mesai_disi`, `ozet_basligi`, `onay_istegi`, `stok_yok`)
- **Ayarlar:** calisma_baslangic, calisma_bitis, icmal_saati, toptanci_telefon
- **Siparisler:** siparis_no, tarih, bayi, kalemler, ara_toplam, iskonto, toplam, durum

### Postgres tabloları
- `islenen_mesajlar(wa_message_id PK, alindi)`: aynı mesaj iki kez işlenmez.
- `konusmalar(telefon PK, durum, taslak_sepet JSON, bekleyen_soru JSON, guncellendi)`
- `siparisler(id, siparis_no UNIQUE, telefon, bayi_adi, kalemler JSON, ara_toplam, iskonto, toplam, durum, mesai_disi, olusturuldu, sepet_hash UNIQUE)`
- `stok_yok_talepler(id, telefon, urun_kodu, istenen_miktar, tarih)`
- `taslaklar(id, alici, metin, tur, durum[bekliyor/gonderildi/iptal], olusturuldu)`: insan onayı modu için.
- `log(id, tarih, adim, girdi, cikti, sure_ms, hata)`

### Mükerrer engelleme (3 katman)
1. Meta mesaj kimliği tekil: aynı webhook iki kez gelirse ikincisi atlanır.
2. Onay anında sepet özeti hash'i tekil: aynı sepet aynı gün iki kez onaylanamaz.
3. Sipariş numarası tekil, sıralı: `SP-YYMMDD-001`.

## 6. Konuşma akışı (durum makinesi)

```
mesaj geldi
 ├─ numara Bayiler'de yok ─▶ "kayıtlı değilsiniz" (sipariş açılmaz, loglanır)
 ├─ durum = SECIM_BEKLIYOR ve mesaj rakam ─▶ seçimi uygula
 ├─ durum = ONAY_BEKLIYOR ve mesaj "onay" ─▶ siparişi yaz, numara ver
 ├─ durum = ONAY_BEKLIYOR ve mesaj "iptal" ─▶ sepeti sil
 └─ yeni sipariş metni
      ├─ satırlara böl ─▶ her satır: miktar, birim, ürün
      ├─ eşleşmeyen / çok benzeyen var ─▶ numaralı seçenek sor (SECIM_BEKLIYOR)
      ├─ stok yetmiyor ─▶ hemen bildir + alternatif öner, stok_yok_talepler'e yaz
      └─ hepsi tamam ─▶ özet: kalemler, adet, tutar, iskonto, toplam + "onay yazın"
                        (ONAY_BEKLIYOR). Mesai dışıysa ek not: "sabah işleme alınacak"
```

- Bilinmeyen birim, eksik miktar gibi durumlarda alan boş bırakılır ve "eksik" diye
  işaretlenir, bayiye sorulur.
- Her adım `log` tablosuna yazılır. Hata yakalanır, loglanır, sunucu çökmez; hata
  kullanıcıya (sana) WhatsApp ya da panel uyarısı olarak bildirilir.

## 7. Uygulama fazları (her faz sonunda kısa test, sonuç gösterilir)

| Faz | İş | Test |
|---|---|---|
| 0 | 5 soruyu sor, cevapları bu dosyaya yaz | - |
| 1 | Klasör, sanal ortam, paketler, `.env` (master.env'den), `.env.example`, `README.md`, Railway CLI kurulumu | Paketler yüklendi, `.env` okunuyor |
| 2 | Bağlantı testi: Postgres, Google Sheet, Composio, WhatsApp | Sana tek test mesajı gider, senin cevabın sunucuda okunup gösterilir |
| 3 | Ürün listesini al (eş anlamlılarla) | 5 kısa isimle arama sonucu tablosu |
| 4 | Bayi listesini al, kayıtsız numara kuralı | Kayıtlı/kayıtsız numara denemesi |
| 5 | Serbest metin ayrıştırıcı | 10 örnek satır: ürün, miktar, birim çıktısı |
| 6 | Belirsiz kalem sorusu (numaralı liste) | "a ürün" gibi belirsiz satır denemesi |
| 7 | Stok kontrolü + alternatif | Stoğu 0 ürün denemesi |
| 8 | Özet + "onay" bekleme | Onaysız sipariş yazılmıyor mu |
| 9 | Siparişi kaydet, numara ver, mükerrer engeli | Aynı onayı iki kez gönder, tek kayıt |
| 10 | Gün sonu icmali | Elle tetikle, icmal metni |
| 11 | Mesai dışı notu | Saat değiştirip deneme |
| 12 | Tek dosyadan yönetim (Sheet: Mesajlar + Urunler) | Sheet'te metin değiştir, cevap değişiyor mu |
| 13 | Log + hata yakalama + bildirim | Bilerek hata üret, log satırı + bildirim |
| 14 | 5 senaryo testi (aşağıda), konuşmalar baştan sona | Konuşma dökümleri |
| 15 | Panel (tek sayfa) | Yerelde aç, kontrol |
| 16 | Railway'e tek komutla canlıya alma, Meta webhook adresini bağlama | Canlı link + gerçek mesaj testi |
| 17 | Teslim belgeleri | - |

## 8. Test senaryoları (Faz 14)

1. **Kısaltmalı:** "3 kl ayç yağ 5lt, 10 ad mak 500" (koli/adet + eş anlamlı)
2. **Yazım hatalı:** "5 koli sunflwer yag, 2 kasa domatez"
3. **Stokta olmayan:** stoğu 0 olan ürün içeren sipariş, alternatif önerisiyle
4. **Kayıtsız numara:** listede olmayan telefondan sipariş, "kayıtlı değilsiniz"
5. **Normal:** temiz bir sipariş, özet, "onay", sipariş numarası

Her biri gerçek akıştan geçirilip konuşma dökümü olarak gösterilecek (WhatsApp'a
gönderilmeden, sunucunun test ucu üzerinden).

## 9. Panel (Faz 15)

Tek sayfa, şifreli (basit panel şifresi `.env`'de):
- Bugünkü siparişler (numara, bayi, toplam, durum)
- Bekleyen onaylar (özet gönderilmiş, "onay" gelmemiş)
- Stokta olmayan talepler
- Bayi bazında toplam (bugün / bu ay)
- (Taslak modu seçilirse) Bekleyen taslak mesajlar: Gönder / İptal düğmeleri
- 60 saniyede bir kendini yeniler

## 10. Kurallar (her fazda geçerli)

- Anahtarlar yalnız `.env` / Railway değişkenlerinde. Kodda anahtar yok. `.env` git'e girmez.
- Müşteri adına gönderim kuralı Soru 2'nin cevabına göre: varsayılan **taslak**.
- Emin olunmayan bilgi uydurulmaz, "eksik" diye işaretlenir.
- Hata çökme yaratmaz: her istek try/except, log, bildirim.
- Mükerrer kayıt yok (Bölüm 5).

## 11. Teslim listesi (Faz 17)

- Canlı panel linki (Railway)
- 5 satırlık müşteri özeti (ne yapar, günde kaç dakika kazandırır, ne yapmaz, aylık maliyet)
- Çalıştırma / durdurma komutları
- İkinci müşteriye taşıma için 5 madde (WhatsApp numarası + Meta anahtarı, Sheet kimliği,
  Railway projesi + veritabanı, Ayarlar sayfası, panel şifresi)

### Aylık maliyet tahmini (doğrulanacak)
- Railway: ~5-10 $ (sunucu + Postgres, Hobby plan)
- Meta WhatsApp: bayinin başlattığı konuşmaya 24 saat içinde verilen cevaplar ücretsiz;
  icmal gibi şablon mesajlar konuşma başına ücretli (Türkiye için birkaç sent)
- Composio: ücretsiz katman yeterli olabilir, doğrulanacak
- Claude Haiku (yalnız dağınık mesajlarda): ~1-3 $

## 12. Cevaplar (Faz 0'da doldurulacak)

Cevaplar 2026-11-05:

1. WhatsApp numarası: **Yok.** Meta geliştirici hesabı + ücretsiz test numarası birlikte
   açılacak (şirket gerekmez; test numarası 5 kayıtlı alıcıya mesaj atabilir). Gerçek
   müşteriye geçişte müşterinin şirketiyle işletme doğrulaması yapılır.
   Bu beklerken Faz 1, 3-15 test ucu üzerinden ilerler; WhatsApp yalnız Faz 2 ve 16'yı bloklar.
2. Taslak kuralı: **İki mod, ayardan seçilir.** `GONDERIM_MODU=onay` (varsayılan: cevaplar
   panelde taslak bekler, insan "Gönder"e basar) veya `otomatik`. Ayarlar sayfasından değişir.
3. Veri yeri: **Onaylandı.** Ürün/Bayi/Mesajlar/Ayarlar Google Sheet'te; sipariş, durum,
   log Postgres'te; onaylı sipariş Sheet'e de kopyalanır.
4. Saatler: **Onaylandı** (hafta içi 08:30-18:00, icmal 18:30, Europe/Istanbul).
   Test alıcı numarası ve toptancı numarası: _henüz alınmadı, tekrar sorulacak_
   (toptancı numarası şimdilik kullanıcının kendi numarası).
5. Gerçek liste: **Yok.** Gerçekçi örnek liste hazırlanacak (gıda toptancısı, ~30 ürün,
   6 bayi, eş anlamlılarla).
