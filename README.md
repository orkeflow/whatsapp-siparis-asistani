# Tezgah Yazılı Sipariş (eski adı: WhatsApp Sipariş Asistanı)

Bayiler siparişi firmanın **Telegram botunda düğmelerle ya da yazarak** verir: ürün grubu → ürün → miktar → sepet → özet,
ya da "5 koli yağ 2 çuval şeker" gibi serbest metin (2026-12-20'den beri). Yazılı mesajı kurallar (ve açıksa yapay zeka)
yorumlar; ürün, fiyat, stok ve onay her zaman kuralla, ürün listesinden yapılır. Asistan stok ve
iskontoyu hesaplar, özet gönderir; bayi **Onayla** düğmesine basınca siparişi numaralı olarak kaydeder.
Her onaylanan siparişi toptancıya anında bildirir, gün sonunda icmal hazırlar (iptal edilen siparişler sayılmaz). Müşteri her şeyi tek sayfalık panelden görür.
Deneme ya da abonelik bitimine 3 günden az kalınca ve süre bitince firma sahibine ve Orkeflow'a birer kez haber gider;
süresi bitmiş firmaya yazan bayiye günde bir kez "sipariş hattı şu an kapalı" cevabı döner.

## Kanal: Telegram (2026-12-07'den beri), WhatsApp kenarda

- Her firmanın kendi botu vardır (BotFather'dan, firmanın adıyla). Bot Orkeflow Manager'dan bağlanır ve kaldırılır;
  yalnız firmanın kendi panelinde (Telegram Bağlantısı) görünür, `/yonetim` ekranında gösterilmez. Sunucu botu doğrular (`getMe`), mesaj adresini kurar
  (`setWebhook`, adres `/webhook/telegram/<firmaya özel anahtar>`), bot anahtarını `SIFRELEME_ANAHTARI` ile şifreli saklar.
  Telegram'ın yolladığı gizli başlık adresteki anahtardan `SIFRELEME_ANAHTARI` ile türetilir; adres görünse bile tahmin edilemez.
- Bayi botu bir kez başlatır ve **Numaramı paylaş** düğmesine basar. Telegram'ın verdiği numara (yalnız kişinin kendi numarası
  kabul edilir) bayi listesindeyse ya da gün sonu raporunun numarasıysa Telegram hesabı o telefona bağlanır (`telegram_baglar`).
  Sipariş akışı bayiyi yine telefon numarasıyla tanır; `akis.py`, siparişler ve panel değişmedi.
- **Telegram'da sipariş düğmelerle ya da yazarak verilir.** Düğmeli akış (`app/menu.py`): ana menü → ürün grubu → ürün → miktar (hazır miktarlar ya da tuş takımı) → sepet → özet → Onayla. Yazılı mesaj (`main._telegram_isle` → `akis.Asistan.mesaj_isle`) WhatsApp sürümündeki sipariş motoruna gider: yazım hatası, Türkçe karaktersiz yazım, kısaltma (kl, pk), sayı kelimeleri, alt alta satırlar; sepet komutları (`app/duzenleme.py`: "yağı çıkar", "yağı 5 koli yap", "10 değil 100", "bundan 2 tane daha", "siparişimi göster", "şimdilik beklet", "hepsini iptal et", fiyat sorusu). Eksi/sıfır, satış birimine uymayan buçuklu miktar ve belirsiz ürün bayiye sorulur; sipariş yalnız özetten sonra açık onayla kesinleşir. Aynı bayinin eşzamanlı mesajları sırayla işlenir (bayi kilidi). Fotoğraf ve ses işlenmez, menü gösterilir. Ürünler panelin Ürünler bölümünden (elle ya da Excel) gelir; "Grup" sütunu bayinin gördüğü grupları belirler, boş grup "Diğer" olur. Stok, alışılmadık miktar ve personel kontrolü WhatsApp'taki sipariş akışının aynısıdır. Düğmeli akışın cevapları onay modunda da taslak beklemez.
- Gün sonu raporu ve "yeni sipariş" bildirimi de rapor numarasının Telegram'ına gider; o kişi de botu bir kez başlatmalıdır.
  Başlatmamışsa mesaj panelde "botu başlatmadı" diye bekler, teknisyen firma panelinde uyarır.
- WhatsApp (Kapso) kodu silinmedi. Firma bazında `kanal` alanı vardır (`telegram` | `whatsapp`); `/yonetim` ekranında
  WhatsApp kurulumu yoktur, yalnız hala o kanaldaki firmada "Telegram'a geç" görünür; WhatsApp'a dönüş `POST /yonetim/firmalar/<id>/kanal` ucuyladır. Geri dönüş tarifi: `TELEGRAM_GECIS.md`.

## İki panel, tek giriş (şema 15, 2026-12-26)

Tezgah Sesli Sipariş (telefon) bu uygulamanın içindedir. Çok firmalı kurulumda girişten sonra `/secim` kart ekranı açılır:

- **Yazılı Sipariş** `/panel`: Telegram siparişleri. **Sesli Sipariş** `/sesli`: telefon siparişleri. Paketin dışındaki kart soluktur.
- Firmanın panellerini yalnız Orkeflow yöneticisi seçer: `/yonetim` > firma > Teknik ayarlar > Paneller (`firmalar.yazili_acik`, `firmalar.sesli_firma_id`).
- Sesli tarafın **ayrı veritabanı** vardır (`TEZGAH_DATABASE_URL`). Ürün, bayi, stok ve siparişler ortak değildir. Adres yoksa ya da
  veritabanı kapalıysa Yazılı tam çalışır, yalnız sesli kart kapanır. `/saglik` bunu `sesli` alanında söyler: ok, ulasilamiyor, kapali.
- Telefon uçları eski sunucudakiyle aynıdır: `/vapi/{kisa_ad}`, `/f/{kisa_ad}/arac/*` (anahtar: `X-Tezgah-Anahtar`).
- İzinler `app/yetki.py`'dendir: görmek `siparis.gor`, ilerletmek `siparis.ilerlet`, iptal `siparis.karar`, ürün adı önerisi `urun.duzenle`.
  Yazılı'nın deneme ya da üyelik bitişi sesli paneli kilitlemez; durdurulan firma ikisine de giremez.
- Kod `app/sesli/`, denemeler `tests/sesli/`, araçlar `araclar/sesli/` (firma ekleme, ürün ve bayi yükleme, şema, Vapi kontrolü).

## Tanıtım sayfası ve tezgah.orkeflow.com (2026-12-31)

- `/` çok firmalı kurulumda tanıtım sayfasıdır (`app/tanitim.html`, `app/varlik/tanitim/`); demo `/demo`, tek firma `/panel` açar. Düz HTML ve CSS,
  JavaScript yok. Sayfadaki bot konuşması ve panel görüntüsü örnek veriyle bu uygulamadan alınmıştır. Fiyat ve müşteri adı yazılmaz.
- `/giris` ve bütün giriş adımları `app/giris.html` kalıbını kullanır: 900 px üstünde solda tanıtım, sağda form; altında yalnız form.
- **Alan adı Cloudflare'deki kapıdan gelir** (`kapi/`, Worker `tezgah-kapi`): `*.orkeflow.com` Railway'de örnek sitelerin servisine kayıtlı olduğu için
  Railway `tezgah.orkeflow.com`'u bu servise eklemiyor. Kapı isteği Railway adresine iletir, `/varlik` dışında hiçbir şeyi önbelleğe almaz
  (Excel ve PDF'ler firmaya özeldir), `/webhook`, `/ic`, `/vapi`, `/f`, `/test` yollarını iletmez.
- `KAPI_SIRRI` iki tarafta aynıdır (Railway değişkeni ve Worker gizli değeri). Sunucu gerçek ziyaretçi adresini yalnız bu sırla gelen istekte okur;
  yoksa şifre deneme sınırı bütün ziyaretçileri tek kişi sayar.
- `PANEL_ADRESI` kişilerin gördüğü adres, `WEBHOOK_ADRESI` botların ve Kapso'nun yazdığı adrestir. İkincisi Railway adresinde kalır; değişirse
  teknisyen bütün botları yeniden kurar. Eski adreste yalnız `/` ve oturumsuz `/giris` yeni adrese yönlenir.
- Denemeler: `tests/test_tanitim.py` ve `node --test kapi/kapi.test.mjs`.

## Siparişten teslimata (şema 13, 2026-12-24)

Aynı botta iki ekran vardır. Rol her mesajda sunucuda yeniden belirlenir (`main._telegram_yetkisi`), kullanıcı seçemez.

| Kim | Nasıl belirlenir | Ekran |
|---|---|---|
| Bayi | Doğrulanmış telefonu bayi listesinde | `app/menu.py` (sepet), `app/bayi_siparisleri.py` (Siparişlerim, düzenleme, iptal, teslim, sorun, tekrar); düğmeler `m:` |
| Toptancı | Doğrulanmış telefonu rapor numarası | `app/toptanci_menu.py`; düğmeler `p:`; firma yöneticisi yetkisi |
| Personel | Panelde Personel bölümünde telefonu yazılı ve hesabı açık | Aynı toptancı ekranı, kendi panel izni kadar |

- **Kurallar tek yerde:** `app/siparis_servisi.py`. Panel uçları ve Telegram aynı işlevleri çağırır. Durum, stok, talep, geçmiş ve gidecek haber
  tek veritabanı işleminde yazılır; mesaj işlem bittikten sonra gönderilir. İşlem içinde canlı katalog okunmaz (`Katalog.anlik`), yoksa kilitlenir.
- **Yol:** kontrol_bekliyor → hazirlaniyor → hazir → yolda → teslim. Bayi kontrol_bekliyor / yeni / sabah_islenecek siparişini doğrudan düzenler ya da
  iptal eder; hazirlaniyor / hazir siparişte yalnız talep açar; yolda ve teslimde ikisi de kapalıdır. Bekleyen talep varken sipariş yola çıkmaz.
- **Talepler ve sorunlar** `siparis_talepleri` tablosundadır; sipariş durumuna karışmaz. Aynı siparişte aynı türden tek açık talep olur.
- **Teslim kaynağı** `siparisler.teslim_kaynagi`: `bayi` (bayi doğruladı), `panel` ya da `telegram` (elle kaydedildi).
- **Eski düğmeler:** düğme siparişin sürümünü taşır; sipariş değiştiyse işlem yapılmaz, güncel hali gösterilir.
- **Gidemeyen haber:** `taslaklar.olay` aynı haberin ikinci kez oluşmasını engeller. Kesin gitmemişse 2, 10 ve 30 dakika sonra yeniden denenir;
  gitmiş olabilecek (cevabı gelmeyen) mesaj kendiliğinden denenmez. Sipariş işlemi hiçbir durumda tekrarlanmaz.
- **Yarım kalan düzenleme ya da sorun yazısı** açık sepetten ayrı, `konusmalar` tablosunda `<telefon>#is` anahtarında ve `BOS` durumunda durur, 60 dakikada düşer.
- **Hazır metinler:** kurulumla gelen eski metin firmada aynen duruyorsa yeni varsayılan gösterilir (`katalog.ESKI_VARSAYILANLAR`); firmanın değiştirdiği metne dokunulmaz.
- Testler: `tests/test_siparis_teslimat.py` (20 senaryo), `tests/test_rls_postgres.py` (gerçek Postgres, eşzamanlı işlem).

## Mimari

Çok firmalı yapı tek Railway `Postgres` ve mevcut `siparis-asistani` servisidir (`COK_FIRMA=evet`). Etkin kanal Telegram: her firmanın kendi botu vardır, mesaj adresindeki firmaya özel anahtar firmayı seçer. (Kenardaki WhatsApp yolunda tek Orkeflow Kapso projesinde her müşterinin kendi numarası bulunur; webhook `phone_number_id` ile firmayı seçer.) Testler aynı veritabanındaki "Orkeflow Test" firmasında yapılır.

Firma verileri `firma_id` ve Postgres RLS (`app.firma_id`) ile ayrılır. `DATABASE_URL`, süper kullanıcı olmayan ve RLS'i atlayamayan `siparis_uygulama` rolünü kullanır; `DATABASE_ADMIN_URL` yalnız şema ve göç içindir. E-posta ve şifreyle `/giris`, firma için `/panel`, Orkeflow için `/yonetim` kullanılır. Yeni müşteri bu ekranda Ayarlar → Gelişmiş Yönetim → Yeni Firma ile eklenir; yeni proje, servis veya veritabanı açılmaz.

Canlıda (2026-11-15'ten beri) bu yapı çalışır; eski deneme verisi yedeklenip temizlendi, adımlar `TEK_VERITABANI_PLANI.md` içindedir. Demo servisi `DEMO_MODU=evet` ile tek firma modunda, konteyner içi geçici SQLite dosyasında değişmeden çalışır.

## Parçalar

| Parça | Görevi |
|---|---|
| Railway | Sunucu (FastAPI) + Postgres: ürünler, bayiler, mesaj metinleri, ayarlar, siparişler, konuşma durumu, taslaklar, log |
| OpenAI | Bayi mesajını anlar (`gpt-5.4-mini`): kalemler, "geçen seferki" atfı, fiyat talebi, yazılı seçim, sohbet ve durum sorusu |
| Telegram | Firma başına bot: gelen `/webhook/telegram/<anahtar>`, giden mesaj ve mesaj altı düğmeler (`app/telegram.py`) |
| Kapso | (kenarda) WhatsApp: gelen mesaj `/webhook/kapso`, giden mesaj, müşteri bağlantı linki |
| Panel | Firmanın rollü iş ekranı: Genel Bakış, Siparişler, Onay Merkezi, Ürünler ve Stok, Bayiler, Raporlar, Mesaj Merkezi, Telegram Bağlantısı, Personel, Ayarlar, Destek (aşağıda "Panel") |

```
app/
  yapay_zeka.py   OpenAI ile mesajı yapılandırılmış yoruma çevirir (ürün seçmez, fiyat vermez)
  eslestirme.py   serbest metni satır/miktar/birim/ürüne çevirir, eş anlamlı + yazım hatası eşleştirme
  akis.py         konuşma: kayıt kontrolü, soru, stok, özet, onay, kayıt, icmal
  katalog.py      ürün/bayi/mesaj/ayar okuma (veritabanı), önbellek; örnek veri yükleme
  depo.py         Postgres/SQLite: bütün tablolar, stok düşme/iade, mükerrer engeli
  yonetim.py      ürün/bayi doğrulama, Excel içe/dışa aktarma, mesaj açıklamaları
  oturum.py       panel girişi (çok firmada e-posta, tek firmada ortak şifre; imzalı çerez)
  telegram.py     Telegram botu: gönderim, mesaj altı düğmeler, gelen güncellemeyi çözme, bot kurulumu
  mesajlasma.py   Kapso/Meta gönderimi (kenarda), webhook çözme, taslak/otomatik gönderim
  teknisyen.py    5 dakikada bir kontrol, basit onarım (yeniden deneme, takılan mesajı yeniden işleme, kaçan icmal),
                  firma eksikleri panelde uyarı, hata haberi Telegram'a (23:00-08:00 sessiz, sabah özeti)
  hata_bildirimi.py  panelden Orkeflow'a "Hata bildir": doğrulama (günde 10, 10 dk çift basış engeli), gönderim anının
                  maskeli bağlamı, yönetim ekranında durum (yeni → inceleniyor → çözüldü/reddedildi) ve firmaya cevap;
                  yeni bildirim Telegram'a (teknisyen botu, sessiz saatte sabah toplu)
  teshis.py       teknisyen bildirimi anlar: kayıtlardan gerçekler, yapay zeka (yoksa kural) teşhisi, ön koşullu onarım
                  (bot adresini yenile, gidemeyeni yeniden gönder, takılanı yeniden işle); tutarsa kendisi kapatıp firmaya yazar
  main.py         webhook, panel ve yönetim uçları, test ucu, gün sonu ve teknisyen zamanlayıcısı
  panel_uclari.py panelin okuma, rapor, dosya, personel ve Telegram uçları (main.py'deki kayıt uçlarının yanında)
  siparis_servisi.py  siparişin bütün kuralları (panel ve Telegram ortak)
  bayi_siparisleri.py, toptanci_menu.py, siparis_ekranlari.py  Telegram'daki sipariş yönetimi ekranları
  teknik_yonetim.py  `/yonetim` ekranının okuma uçları (genel, firmalar, sağlık, işlem kayıtları), bağlantı kontrolü, kullanıcı rolü;
                  firma ve lisans merkezi Orkeflow Manager'dır; Manager'ın yönettiği firmada lisans ve aç/durdur oradan gelir (app/manager_kapisi.py), buradaki elle işlem reddedilir
  yetki.py        roller ve tek izin tablosu
  raporlar.py     dönem hesabı, Genel Bakış sayıları ve 9 rapor
  sorgular.py     sayfalı ve filtreli listeler
  pdf.py          sipariş ve rapor PDF'i, karekod
  panel.html      panelin iskeleti; ekranlar varlik/panel/*.js, görünüm varlik/panel/tema.css
  yonetim.html    Tezgah · Teknik Yönetim iskeleti; ekranlar varlik/yonetim/*.js, ortak parçalar varlik/panel/cekirdek.js'ten
  giris.html
araclar/musteri_linki.py   yeni müşteri için Kapso WhatsApp bağlantı linki
senaryolar.py           5 örnek konuşmayı baştan sona çalıştırır
tests/                  otomatik denemeler
```

## Kurallar nasıl sağlanıyor

- **Müşteri adına gönderim yok:** `gonderim_modu=onay` iken (panelde Firma bilgileri, yalnız yönetici değiştirir) bayiye giden her
  mesaj panelde taslak bekler, "Gönder"e basılınca gider. `otomatik` yapılırsa doğrudan gider. Toptancının kendisine
  giden yeni sipariş bildirimi ve icmal her iki modda da doğrudan gider (rapor numarası yoksa bildirim atlanır).
- **Mükerrer yok:** Meta mesaj kimliği bir kez işlenir; her sepetin tekil kimliği ikinci onayı
  engeller; aynı gün aynı içerikli sipariş özetinde uyarı çıkar. Özetteki "Onayla" düğmesi sepetin o anki
  içeriğine bağlıdır: eski özetin düğmesi sipariş açmaz, güncel özet yeniden gönderilir.
- **Tahmin yok:** Telegram'da bayi ürünü listeden düğmeyle seçer. Kenardaki WhatsApp yazılı akışında eşleşme kesin
  değilse numaralı seçenek sorulur. Fiyat/stok boşsa "eksik" yazılır.
- **Yapay zeka yalnız anlar (yalnız kenardaki WhatsApp yazılı akışı; Telegram düğmeli akışta kullanılmaz):** OpenAI mesajı yorumlar; ürünü listeden seçmek, fiyat, stok, özet ve onay kuralla
  yapılır. Yapay zekanın serbest cevabı yalnız sohbet ve konu dışı sorularda gider, rakam içeriyorsa gönderilmez
  (fiyat, saat, teslim sözü veremez). Onay niyeti sipariş açmaz, özet düğmeyle yeniden gelir. OpenAI hata verir ya
  da anahtar yoksa kural yolu çalışır; her çağrı `islem_log`'a `yapay_zeka` adımıyla (token, önbellek oranı) yazılır.
  Kapatmak için `YAPAY_ZEKA=kapali`. Demoda varsayılan kapalı.
- **Son kontrol personelde:** bayi bir üründe daha önce aldığı en büyük miktarın 3 katından fazlasını (ve en az 5
  fazlasını) girerse özetten önce sorulur ("500 koli yazdınız, daha önce en fazla 50 alındı"); bayi teyit eder, yeni
  miktarı yazar (eskisinin yerine geçer) ya da kalemi çıkarır. Bayinin o üründe geçmişi yoksa bütün bayilerinki ölçü
  alınır. `personel_kontrolu` açıkken (Firma bilgileri, varsayılan açık) onaylanan sipariş "Kontrol bekliyor" olur;
  personel panelden miktarı Düzelt (0 kalemi çıkarır; tutar ve stok yeniden hesaplanır, bayinin yazdığı miktar kalemde kalır), Onayla (hazırlanıyor; düzeltilen kalem bayiye "siz X yazmıştınız" notuyla gider) ya da sebep yazarak Reddet (iptal, stok geri) der, sonuç bayiye taslak
  beklemeden gider. Teyit edilen kalem panelde ve toptancı bildiriminde "olağan dışı miktar" olarak işaretlidir.
- **"Geçen seferki" (kenardaki WhatsApp yazılı akışı):** "geçen seferki yağdan 10 koli" bayinin son 10 siparişinde (180 gün, iptaller hariç) aranır;
  ürünü içeren en son siparişte tek ürün varsa sepete "geçen siparişinizden: SP-…" notuyla girer, birden çoksa
  yalnız onlar sorulur, yoksa söylenir ve yalnız tarife uyan ürünler sorulur. "Eski fiyattan" talebinde fiyat
  değişmez: özete eski/yeni fiyat notu, toptancı bildirimine "bayi eski fiyatı istedi" notu düşer.
- **Çökme yok:** Her mesaj ayrı yakalanır, `islem_log` tablosuna yazılır, `YONETICI_TELEFON`'a
  bildirilir, panelde "Son hatalar"da görünür.
- **Giriş güvenliği:** tek firmadaki panel çerezi OTURUM_ANAHTARI ile imzalanır (yoksa açılışta rastgele); şifreler
  çerezden çevrimdışı denenemez. Basic şifre yolunun ortak deneme sınırı vardır (15 dakikada 8 hata).
- **Excel yükleme:** gövde 5 MB'ı geçince okunmaz; dosya açıldığında 50 MB'ı geçerse openpyxl'e verilmeden reddedilir;
  okuma ayrı iş parçacığında yapılır.
- **Onayda güncel liste:** bayi onay verdiğinde sepet ürünün güncel fiyatı, stoğu ve satış durumuyla yeniden
  denetlenir. Fiyat değiştiyse, ürün satıştan kalktıysa ya da stok azaldıysa sipariş açılmaz; bayiye yeni özet ya da
  stok sorusu gider, yeniden onay beklenir.
- **Başka bayinin bilgisi:** olağan dışı miktar ölçüsü bayinin kendi geçmişinden değil de bütün bayilerden geliyorsa
  bayiye miktar söylenmez (`miktar_teyit_sorusu_genel`).
- **Meta imzası:** `WHATSAPP_APP_SECRET` boşsa `/webhook` hiçbir isteği kabul etmez.
- **Ortak deneme sınırları:** adres başlığı değiştirilebildiği için tek firmalı girişte (15 dakikada 100 hata) ve demoda
  (10 dakikada 300 oturum, 3000 mesaj) herkes için ortak üst sınır var; sınırlayıcılar bellekte büyümez.
- **Gelen numara:** WhatsApp gönderen numarası ülke koduyla eşleşir (`gelen_numara`); 10 haneli yabancı numaraya
  Türkiye öneki eklenmez, bir bayinin yerine geçemez.
- **Anahtarlar** yalnız `.env` (yerel) ve Railway değişkenlerinde.

## Panel

- **Roller** (`app/yetki.py`): firma yöneticisi, sipariş, depo, izleyici. İzin sunucuda denetlenir, menü yalnız görüneni çizer. Depo satış
  fiyatını görür ama form, liste ve Excel dahil hiçbir yoldan değiştiremez. İzleyicinin bölümlerini yönetici tek tek seçer. `orkeflow` rolü
  firma tarafından verilemez.
- **Hesap kuralları** (`app/raporlar.py`): geçerli sipariş iptal dışındaki her şeydir. Personel onayı bekleyen sayısı tarih seçiminden
  bağımsızdır. Önceki dönem boşsa yüzde gösterilmez. Fiyatı eksik sipariş varsa tutar "kesin değil" diye işaretlenir. Saat İstanbul'dur.
- **Eşzamanlı değişiklik:** sipariş `surum` ile, stok ve fiyat formun açıldığı andaki değerle korunur; geç kalan 409 alır ve hiçbir şey yazılmaz.
- **Kayıtlar:** kritik her işlem `denetim_kayitlari`, her stok değişimi `stok_hareketleri` tablosuna aynı işlemde yazılır (şema 12).
- **Gün sonu raporu:** `GET /panel/icmal/onizleme` hiçbir şey göndermez; `POST /panel/icmal` gönderir. Elle gönderilen günün raporu kendiliğinden
  ikinci kez gitmez.
- **Dosya sürümü:** ekran dosyaları `/varlik/v-<sürüm>/` altından verilir, sürüm sunucu açılırken hesaplanır. Yerelde JS ya da CSS değişince
  sunucuyu yeniden başlatın.

## Yerelde çalıştırma

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env      # değerleri doldur
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python senaryolar.py
.\.venv\Scripts\python -m uvicorn app.main:app --port 8077
# panel: http://127.0.0.1:8077/panel  (şifre: PANEL_SIFRE)
```

`.env` içindeki `DATABASE_URL` canlı veritabanını gösterebilir; denemeden önce SQLite adresi verin. Firma ayrımı (RLS) ve şema geçişi testleri
yalnız `TEST_PG_ADMIN_URL` yerel bir Postgres'i gösterirse koşar, yoksa atlanır.

## Canlıya alma

Railway servisi GitHub deposuna (orkeflow/whatsapp-siparis-asistani, `main`) bağlıdır: `main`'e her yüklemede kendiliğinden canlıya alınır.

```powershell
git commit -am "değişiklik"
.\yonet.ps1 guncelle      # testler + git push
```

Railway değişkenleri `.env.example` içinde açıklanır. Çok firmalı canlıda `DATABASE_URL` uygulama rolünü, `DATABASE_ADMIN_URL=${{Postgres.DATABASE_URL}}` yönetici bağlantısını kullanır.
Meta panelinde webhook adresi: `https://<railway-alan-adi>/webhook`, doğrulama metni `WHATSAPP_VERIFY_TOKEN`,
abonelik alanı `messages`.

## Bilinen sınırlar

- Onaylanan sipariş stoktan düşer (stok eksiye inmez); panelde iptal edilen siparişin stoğu geri eklenir. Stoğu boş bırakılan ürünlerde stok takibi yapılmaz.
- Sesli mesaj ve fotoğraf okunmaz; bayiden yazılı mesaj istenir.
- Gün sonu icmali ve yeni sipariş bildirimi önce düz mesaj dener. Toptancı son 24 saatte hatta yazmadıysa Meta düz
  mesajı reddeder; o zaman özet onaylı şablonla (`app/sablonlar.py`) "Detayı göster" düğmesiyle gider, düğmeye basınca
  tam metin gelir. Şablonlar müşteri numarası bağlanınca `python araclar/sablon_olustur.py` ile bir kez onaya gönderilir
  (Kapso deneme numarası şablon desteklemez). Sipariş olmayan gün icmal gönderilmez (panelden elle istenirse gider).
