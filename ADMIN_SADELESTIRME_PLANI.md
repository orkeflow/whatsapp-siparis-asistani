# Süper admin sadeleştirme planı (2026-11-17)

Durum: KODLANDI (dal admin-sadelestirme, 2026-11-17), testler 179 geçti; Postgres testleri ve canlıya alma kullanıcı onayı bekliyor.
Kararlar (kullanıcı "Başla" dedi, öneriler kabul): K1 deneme başlamadan sipariş yok; K2 "Diğer" altında tek "Ücretli üyelik başlat";
K3 firma adına tıklayınca panel açılır; K4 geçersiz: kullanıcı Aygün Gıda'nın deneme verisi olduğunu, SİLİNECEĞİNİ söyledi.
Bu yüzden korunan firma yalnız orkeflow-test (kodda ve Postgres tetikleyicisinde). Aygün Gıda canlıda yeni Firma Sil ile silinecek.
Kaynak istek: "ORKEFLOW SÜPER ADMİN PANELİ GELİŞTİRME" promptu (8 bölüm).
Dayanak: main f458ba8, şema 4, son yedek yedekler/yedek_20261117-1458.json.

## 0. Mevcut durum (yedekten, 14:58)

| Firma | plan | deneme_bitis | Kapso müşteri | Numara | Not |
|---|---|---|---|---|---|
| orkeflow-test | suresiz (kodda zorunlu) | - | 9a354a43… | 597907523413541, bagli | Test firması. Deneme hiç kullanılmadı. |
| aygun-gida | deneme | 2026-12-29 | 51857054… | yok | Açılışta otomatik 14 gün (2026-12-01), sonra 14:45'te iki kez "+14 gün" basıldı → 42 gün. **Belirsiz kayıt.** |
| varsayilan | suresiz | - | ac6b62b8… | yok | 2026-11-17 yerel kontrolde yanlışlıkla açıldı. Kapso'da da müşteri kaydı var. Karar bekliyor. |

Satır sayıları: orkeflow-test 6 sipariş, 30 ürün, 7 bayi, 39 taslak; aygun-gida yalnız ayar + mesaj metni + 1 kullanıcı; varsayilan yalnız ayar + mesaj metni.

## 1. Kaldırılacak düğmeler (yalnız arayüz)

| Düğme | Uç | Sonuç |
|---|---|---|
| Panelini aç | POST /yonetim/firmalar/{id}/gec | Uç kalır. **Etki:** yönetici başka firmanın paneline geçemez; girişte son firmaya düşme davranışı (dd5c14c) sabit kalır. Karar gerekli (K3). |
| Aboneliği başlat | POST …/abonelik islem=baslat | Uç kalır. **Etki:** ücretli müşteriye geçişin arayüzü kalmaz. Karar gerekli (K2). |
| Süresiz yap | …/abonelik islem=suresiz | Aynı. |
| Numarayı elle bağla | POST …/numara | Uç kalır; pencere (numara-penceresi) silinir. |
| Numarayı otomatik eşle | POST …/numara-esle | Uç kalır; işlev "WhatsApp Bağlantısını Yönet" içindeki "Kapso'dan yenile"ye taşınır (aynı _numara_esle). |

"+14 gün deneme" (islem=uzat) ucu **kapatılır** (409), çünkü tekrar basılınca süre uzatıyor; aygun-gida'daki 42 gün bunun sonucu.

## 2. Otomatik eşleşme: eksik bulundu

- Kapso → sunucu numara olayları proje düzeyindeki webhook'a bağlı. Son bilgiye göre bu webhook **henüz açılmadı** ("Kapso bağlantı haberlerini aç" hiç basılmadı). Açılmadıkça otomatik eşleşme yalnız müşteri bağlantıdan sonra aynı tarayıcıda panel oturumu açıkken (/baglandi sayfasının isteği) olur.
- Çözüm: düğmeye bir kez basmak (Kapso'ya yazan dış işlem, kullanıcı onayıyla). Önce Kapso'da var mı diye salt okuma kontrolü.
- Ek açık: yöneticinin link ucu (/yonetim/…/baglanti-linki) numarası bağlı firmada da link üretiyor (müşteri ucunda bu engel var) ve kopmuş bağlantıda `reconnect_phone_number` göndermiyor. İkisi de düzeltilecek.

## 3. WhatsApp Bağlantısını Yönet

Tek pencere. Yeni salt okuma ucu `GET /yonetim/firmalar/{id}/whatsapp`:

- Veritabanından: firma kimliği, kapso_musteri_id, kapso_numara_id, whatsapp_numara, kapso_waba_id, baglanti_turu, baglanti_durumu, baglanti_tarihi.
- Kapso'dan (canlı, salt okuma): müşteri kaydı var mı, External ID == firma kimliği mi, aynı External ID ile kaç kayıt var (CiftMusteri), bu müşteriye bağlı numaralar, numarada bizim mesaj webhook'umuz var mı.
- islem_log'dan bu firmanın son 10 bağlantı olayı ve hatası: baglanti_linki, numara_esle, numara_olayi, firma_numara, baglanamadi.
- Sonuç tek satır karar: Bağlı / Kopmuş / Link açıldı, müşteri bekleniyor / Hiç başlanmadı / Uyuşmazlık (açıklamalı).

Pencere eylemleri:
1. **Kurulum linki oluştur** (mevcut uç; bağlıysa engelli, kopmuşsa yeniden bağlama linki). Kapso'da Business App ve Dedicated Number seçenekleri zaten açık (`allowed_connection_types`).
2. **Kapso'dan yenile**: durum okunur; numara bağlı değilse ve müşteriye ait tek numara varsa _numara_esle ile bağlanır. Birden çok numara ya da başka firmaya ait numara varsa hiçbir şey yazılmaz, sebep gösterilir.
3. Linki kopyala.

Kurallar (mevcut kod zaten sağlıyor, testle korunacak): External ID = firmalar.id; müşteri bulunamazsa açılır, varsa yeniden kullanılır (yinelenen kayıt yok); mesajlar phone_number_id → firma ile yönlenir; KAPSO_API_KEY ve KAPSO_WEBHOOK_SECRET istemciye hiç dönmez. Hata metinlerinde Kapso cevap gövdesi kırpılır, anahtar yazılmaz.

## 4. Firma bazlı 14 günlük deneme

### Şema 5 (yalnız ekleme, satır silmez)
- `firmalar.deneme_baslangic TEXT` (TR saati, saniyeli ISO). `deneme_bitis` yeni denemelerde saniyeli tutulur (başlangıç + 336 saat). Eski yalnız tarihli değer "o günün sonu" okunur.
- Yeni plan değeri `baslamadi`.
- Göç: `plan='deneme'` olan her firmada `deneme_baslangic = olusturuldu` yazılır (hak kullanılmış sayılır), `deneme_bitis` değişmez. Başka hiçbir alan değişmez.
- Postgres tetikleyicisi: `deneme_baslangic` bir kez dolduktan sonra değiştirilemez ya da boşaltılamaz (veritabanı düzeyinde tek hak).

### Davranış
- Yeni firma: `plan='baslamadi'`, deneme alanları boş. Giriş ya da WhatsApp bağlantısı hiçbir şey başlatmaz.
- `POST /yonetim/firmalar/{id}/deneme-baslat`: tek koşullu sorgu
  `UPDATE firmalar SET plan='deneme', deneme_baslangic=?, deneme_bitis=? WHERE id=? AND plan='baslamadi' AND deneme_baslangic IS NULL RETURNING id`.
  Satır dönmezse 409 "Deneme hakkı kullanılmış". Eşzamanlı iki istekten yalnız biri satır alır. Denetim kaydı yazılır.
- Kalan süre okunurken hesaplanır (gün + saat); sayfa yenileme ve sunucu yeniden başlaması etkilemez, zamanlayıcı yok.
- Süre dolunca (mevcut davranış korunur): gelen mesaj işlenmez, panel müşteri için salt okunur, giriş ve geçmiş açık, WhatsApp bağlantısına dokunulmaz, veri silinmez.
- Düğme: baslamadi → etkin "14 Günlük Denemeyi Başlat" + onay penceresi; diğer her durumda görünür ama pasif, yanında sebep (Denemede · 9 gün 4 saat / Deneme süresi doldu / Süresiz plan / Test firması).
- `baslamadi` firmada sipariş alınır mı: **K1**.

### Mevcut firmalar
- orkeflow-test: değişmez (süresiz, düğme pasif "Test firması").
- aygun-gida: hak kullanılmış sayılır, bitiş 2026-12-29 korunur, düğme pasif. 42 günün kısaltılması: **K4**.
- varsayilan: süresiz, değişmez.

## 5. Firma Sil

### Arayüz
Kartta "Tehlikeli işlemler" açılır bölümü: Firmayı durdur + kırmızı çöp kutulu "Firma Sil".
Adımlar: (1) önizleme penceresi: firma adı ve silinecek satır sayıları tablo halinde, Kapso'da kalacaklar ayrı listede; (2) "Verileri indir" (zorunlu); (3) firma adını birebir yaz; (4) "Kalıcı olarak sil" ikinci onay; (5) sunucu bitirene kadar bekleme, başarı yalnız sunucu "silindi + sayım sıfır" dönünce.

### Sunucu
- `GET /yonetim/firmalar/{id}/silme-onizleme`: tablo başına satır sayısı, engeller.
- `GET /yonetim/firmalar/{id}/disa-aktar`: firmanın bütün satırları tek JSON (yedek biçimiyle aynı) + siparişler Excel; islem_log'a `firma_disa_aktarildi` yazılır.
- `POST /yonetim/firmalar/{id}/sil` body `{onay_adi, onay: "KALICI"}`. Engeller (hepsi sunucuda):
  - yalnız Orkeflow yöneticisi (orkeflow_yetki);
  - korunan firma listesi: orkeflow-test, aygun-gida → 409;
  - firma önce durdurulmuş olmalı (o sırada işlenen mesajla yarışmayı önler);
  - son 30 dakikada dışa aktarma yapılmış olmalı;
  - onay_adi == firmalar.ad birebir.
- Tek veritabanı işlemi: `app.firma_id` hedef firmaya ayarlanır, 11 veri tablosundan DELETE (RLS yalnız o firmanın satırını gösterir, diğer firmalar fiziksel olarak dokunulamaz), sonra `kullanicilar WHERE firma_id=?`, sonra `firmalar WHERE id=?`. Aynı işlem içinde sayım tekrar okunur; sıfır değilse ROLLBACK. Hata = hiçbir şey silinmemiş olur (yarım silme yok).
- Aynı işlemde: `silinen_firmalar` (id, ad, silindi, yonetici, sayimlar) mezar kaydı + sistem loguna `firma_silindi`. Kişisel veri (bayi telefonu, sipariş içeriği) yazılmaz.
- Silinen kısa ad yeniden kullanılamaz (mezar kaydı). Sebep: Kapso'daki eski müşteri kaydının External ID'si aynı; yeni firma o kaydı ve numarasını devralırdı.
- Şema 5 yetkileri: uygulama rolüne `DELETE ON firmalar, kullanicilar`; Postgres tetikleyicisi korunan firmayı ve durdurulmamış firmayı silmeyi reddeder (ikinci kilit).
- Bellek: baglamlar.unut(id). Silinen kullanıcıların çerezi kendiliğinden geçersiz (kullanıcı bulunamaz).

### Kapso tarafı (ilk sürümde otomatik işlem yok)
- Kapso müşteri kaydı ve numara olduğu gibi kalır; numaraya gelen mesaj "bilinmeyen_numara" diye loglanır, cevap gitmez. Başka firmalara hiçbir şekilde dokunulmaz.
- Önizlemede yöneticiye Kapso'da kalanlar gösterilir (müşteri kimliği, numara). Kapso'dan silme ve numara webhook'unu kaldırma, API etkileri dokümandan ve deneme hattında doğrulandıktan sonra ayrı adım.

### Yasal saklama
- Siparişler toptancının ticari kaydı; Orkeflow burada veri işleyen. Saklama yükümlülüğü (VUK/TTK) toptancının kendi defterleri için geçerli; o yüzden silmeden önce dışa aktarma zorunlu ve müşteriye teslim edilir. Hukukçu teyidi önerilir.
- Orkeflow'un kendi faturaları bu veritabanında değil.

### Kurtarma
- Silmeden hemen önce `yonet.ps1 yedek` (tam yedek) + firma dışa aktarması. Yanlış silmede kurtarma: yedekten yalnız o firmanın satırları geri yazılır (veritabani_sifirla aracındaki geri yükleme mantığı tek firmaya süzülerek).

## 6. Arayüz

Kart (önem sırasıyla):
- Başlık: firma adı, kısa ad, durum rozeti.
- Bilgi satırı: WhatsApp durumu + numara, deneme durumu, başlangıç–bitiş, kalan gün/saat, bayi, ürün, bugünkü sipariş.
- Ana eylemler: WhatsApp Bağlantısını Yönet · 14 Günlük Denemeyi Başlat · Kullanıcı Ekle.
- Kullanıcı satırları: Yeni Geçici Şifre · Girişini Kapat.
- Tehlikeli işlemler (kapalı açılır): Firmayı Durdur · Firma Sil.
Üstte Yeni Firma. "Kapso bağlantı haberleri" alttaki sistem bölümüne küçülür.
Renkler mevcut tokenlar (turuncu, beyaz, açık gri); mobilde düğmeler tam genişlik, kart boşlukları azaltılır.

## 7. Testler (yazılacak, SQLite + PG prova)

Deneme: yeni firma baslamadi; giriş/bağlantı başlatmaz; başlat 336 saat; ikinci başlatma 409; iki eşzamanlı istekten biri; uzat 409; süre dolunca mesaj işlenmez, panel salt okunur, giriş açık, bağlantı alanları değişmez; şema 5 göçü aygun-gida bitişini korur ve hakkı kullanılmış işaretler; tetikleyici deneme_baslangic değişimini reddeder (PG).
Silme: yönetici olmayan 403; korunan firma 409; aktif firma 409; dışa aktarmasız 409; yanlış ad 422; başarılı silmede diğer firmanın bütün tablolardaki sayımı aynı; ortada hata → hiçbir satır gitmez; kısa ad yeniden açılamaz; silinen kullanıcının çerezi 401.
Kapso: yönet ucu anahtar ve gizli döndürmez; External ID uyuşmazlığı gösterilir; bağlı firmada yönetici linki 409; kopmuş firmada reconnect parametresi gider.
Arayüz: kaldırılan 5 düğme yok; kalan 8 düğme var; pasif deneme düğmesi görünür.
PG prova: canlı yedek geçici veritabanına (TEST_YEDEK) yüklenip şema 4 → 5 göçü ve silme provası `varsayilan` üzerinde.

## 8. Yayın sırası (her adım ayrı onayla)

1. Dal `admin-sadelestirme`, kod + testler (yerel, SQLite).
2. `yonet.ps1 yedek`.
3. PG prova (canlı sunucuda geçici veritabanı).
4. main'e birleştir + `yonet.ps1 guncelle`.
5. Kapso proje webhook'unu aç (dış işlem).
6. İsteğe bağlı: `varsayilan` firmasını yeni Firma Sil ile kullanıcı kendisi siler.

## Kararlar

- K1: Deneme başlamadan firma WhatsApp'tan sipariş alabilsin mi? Öneri: hayır; panel kurulum için açık, asistan cevap vermez.
- K2: Ücretli müşteriyi açma yolu. Öneri: "Diğer" altında tek "Ücretli üyelik" düğmesi kalsın (bitiş tarihli). Alternatif: şimdilik ben elle yaparım.
- K3: Panelini aç gerçekten kalksın mı? Öneri: firma adına tıklayınca panel açılsın (düğme kalabalığı olmadan).
- K4: Aygün Gıda'nın 2026-12-29 bitişi korunsun mu? Öneri: korunsun (istek "mevcut kayıtları koru" diyor).
