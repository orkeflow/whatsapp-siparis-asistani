# WhatsApp Sipariş Hattı: Plan ve Durum

Son güncelleme: 2026-11-07
Durum: **Canlıda.** https://siparis-asistani-production.up.railway.app (panel: `/panel`)

## 1. Hedef

Bayiler telefonla aramak yerine WhatsApp'tan serbest metinle sipariş yazar. Sistem mesajı okur,
ürünleri eşleştirir, stok ve iskonto hesaplar, özet gönderir, bayi "onay" yazınca siparişi
numaralı olarak kaydeder. Gün sonunda toptancıya icmal hazırlanır. Müşteri (toptancı) her şeyi
tek panelden görür ve yönetir.

## 2. Mimari

```
Bayi WhatsApp ──▶ Kapso (Meta resmi WhatsApp altyapısı) ──webhook──▶ Railway: FastAPI sunucu
                                                                          │
                                                   ┌──────────────────────┴───────────────────┐
                                                   ▼                                          ▼
                                       Railway Postgres                                    Panel
                                       - urunler, bayiler                                  - Özet, Siparişler, Ürünler,
                                       - mesaj_metinleri, ayarlar                            Bayiler, Mesaj metinleri
                                       - siparisler, stok_yok_talepler                     - Firma bilgileri formu
                                       - konusmalar, islenen_mesajlar                      - Excel yükle / indir
                                       - taslaklar, islem_log
```

- **Dil / çatı:** Python 3.12 + FastAPI + Uvicorn, sabit sürümlü `requirements.txt`.
- **Veri:** Bütün veri Railway Postgres'te. Ürün, bayi, mesaj metni ve ayarları müşteri
  panelden (Excel ile toplu dahil) yönetir. Sürücü `pg8000`; yerel testte SQLite.
- **WhatsApp:** Kapso. Gelen mesaj `/webhook/kapso` (HMAC imzalı), giden mesaj Kapso'nun Meta
  uyumlu kapısı. Yeni müşteri numarasını Kapso bağlantı linkiyle bağlar
  (`araclar/musteri_linki.py`). Meta doğrudan bağlantı (`/webhook`) yedek yol olarak duruyor.
- **Metin okuma:** Kurallı ayrıştırıcı (miktar + birim + ürün) ve `rapidfuzz` ile kısa isim +
  yazım hatası eşleştirmesi. Kesin değilse tahmin yok, numaralı seçenek sorulur. Yapay zeka
  modeli kullanılmaz.
- **Zamanlayıcı:** APScheduler, her dakika gün sonu icmali saatini kontrol eder.
- **Canlıya alma:** GitHub (orkeflow/whatsapp-siparis-asistani, gizli) `main` dalına her
  yükleme Railway'de kendiliğinden canlıya geçer. `.\yonet.ps1 guncelle` önce testleri çalıştırır.
- **Saat dilimi:** Europe/Istanbul.

## 3. Veri modeli (Postgres)

- `urunler(kod PK, ad, birim, fiyat, stok, es_anlamlilar, alternatif_kod, aktif)`
- `bayiler(telefon PK, bayi_adi, iskonto_orani, aktif)`
- `mesaj_metinleri(anahtar PK, metin)`: bayiye giden bütün cevaplar; panelden düzenlenir.
- `ayarlar(anahtar PK, deger)`: firma bilgileri, çalışma günleri/saatleri, icmal saati,
  rapor numarası, gönderim modu, kurulum durumu.
- `siparisler(siparis_no UNIQUE, gun, tarih, telefon, bayi_adi, kalemler JSON, ara_toplam,
  iskonto_orani, iskonto, toplam, durum, sepet_hash UNIQUE)`
- `stok_yok_talepler`, `konusmalar`, `islenen_mesajlar`, `taslaklar`, `islem_log`

### Stok
Onaylanan sipariş stoktan düşer (eksiye inmez). Panelde iptal edilen siparişin stoğu geri
eklenir, iptalden çıkarılırsa yeniden düşülür. Stoğu boş ürünlerde takip yapılmaz.

### Mükerrer engelleme
1. WhatsApp mesaj kimliği tekil: aynı mesaj iki kez gelirse ikincisi atlanır.
2. Her sepetin tekil kimliği: aynı onay iki kez gelirse ikinci sipariş açılmaz.
3. Aynı gün aynı içerikli sipariş özetinde uyarı verilir.
4. Sipariş numarası tekil, sıralı: `SP-YYMMDD-NNN`.

## 4. Konuşma akışı

```
mesaj geldi
 ├─ numara aktif bayi değil ─▶ "kayıtlı değilsiniz" (sipariş açılmaz, loglanır)
 ├─ düğme "onay:<jeton>" / "iptal:<jeton>" ─▶ jeton güncel sepetle eşleşirse onay / iptal;
 │                                           eşleşmezse işlem yok, güncel özet ya da soru yeniden gider
 ├─ "iptal" ─▶ sepet silinir
 ├─ durum = SORU ve rakam (ya da düğme/liste seçimi) ─▶ seçimi uygula, sıradaki soruya ya da özete geç
 ├─ durum = ONAY ve "onay" ─▶ siparişi yaz, numara ver, stoktan düş
 └─ sipariş metni (yeni ya da ek)
      ├─ satırlara böl ─▶ her satır: miktar, birim, ürün
      ├─ belirsiz / bulunamayan ─▶ numaralı seçenek sor
      ├─ miktar eksik / birim uyumsuz ─▶ sor
      ├─ stok yok / yetmiyor ─▶ hemen bildir + alternatif öner, talebi kaydet
      └─ hepsi tamam ─▶ özet + "ONAY yazın" (mesai dışıysa "sabah işleme alınacak" notu)
```

### Düğmeler
- Özet: "Onayla" ve "İptal" yanıt düğmesi. Onay jetonu = sepet kimliği + sepet içeriğinin özeti; sepet
  değişince eski özetin düğmesi geçersiz olur.
- Seçenekli sorular: adlar 20 harfe sığıyorsa ve en fazla 3 seçenekse düğme, değilse liste (10 satıra kadar,
  tam ad açıklamada). Düğme kimliği rakamdır ("1", "0"), yazıyla cevapla aynı yoldan işlenir.
- Gövde 1024 harfi aşarsa önce düz metin, ardından kısa düğmeli mesaj gider. Miktar sorusunda düğme yok.
- Onay modunda düğmeler taslakla saklanır (`taslaklar.butonlar`), panelde etiket olarak görünür.

Fiyatı boş ürün "eksik" olarak işaretlenir, uydurulmaz. Her adım `islem_log`'a yazılır; hata
yakalanır, sunucu çökmez, yöneticiye bildirim gider.

## 5. Kurallar

- Müşteri adına gönderim: `gonderim_modu=onay` iken bayiye giden her mesaj panelde taslak
  bekler, insan "Gönder"e basar. `otomatik` seçeneği yalnız yöneticiye görünür.
- Anahtarlar yalnız `.env` (yerel) ve Railway değişkenlerinde; kodda ve GitHub'da yok.
- Emin olunmayan bilgi uydurulmaz.

## 6. Panel

- Türkçe giriş sayfası, iki şifre: yönetici (`PANEL_SIFRE`) ve müşteri (`MUSTERI_SIFRE`).
  İmzalı oturum çerezi (7 gün), 15 dakikada 8 hatalı denemede geçici engel.
- İlk girişte firma bilgileri formu (firma adı, yetkili, iletişim telefonu, rapor numarası,
  çalışma günleri ve saatleri, rapor saati).
- Sekmeler: Özet, Siparişler (arama, durum değiştirme, Excel), Ürünler (ekle/düzenle/pasif,
  hücreden fiyat ve stok, Excel), Bayiler (ekle/düzenle/pasif, Excel), Mesaj metinleri.
- Excel yüklemede tek hatalı satır varsa hiçbir şey kaydedilmez, hatalar satır numarasıyla gösterilir.

## 7. Test

- 52 otomatik test (`pytest`): eşleştirme, WhatsApp düğmeleri (eski özetin düğmesi dahil), kayıtsız numara, onaysız kayıt yok, mükerrer,
  iskonto, stok/alternatif, mesai dışı, hata yakalama, icmal, giriş ve oturum, firma formu,
  ürün/bayi/mesaj yönetimi, Excel, stok düşme ve iade, Kapso webhook ve imza.
- `senaryolar.py`: 5 örnek konuşma (kısaltmalı, yazım hatalı, stokta olmayan, kayıtsız numara,
  normal) baştan sona.
- Canlıda uçtan uca doğrulandı: Kapso deneme numarasından gelen sipariş → panelde taslak →
  gönder → ONAY → numaralı sipariş → gün sonu raporu.

## 8. Bilinen sınırlar

- Sesli mesaj ve fotoğraf okunmaz; bayiden yazılı mesaj istenir.
- Gün sonu raporu ve sipariş bildirimi, toptancı son 24 saatte hatta yazmadıysa onaylı şablonla
  (özet + "Detayı göster") gider; şablonlar her müşteri numarasında `araclar/sablon_olustur.py` ile bir kez onaylatılır.
- Kapso deneme numarası yalnız kayıtlı deneme telefonlarına cevap verir; gerçek kullanım için
  müşterinin numarası bağlantı linkiyle bağlanır.

## 9. Teslim

`TESLIM.md`: panel adresi, müşteri özeti, çalıştırma/durdurma komutları, ikinci müşteriye
taşıma adımları.
