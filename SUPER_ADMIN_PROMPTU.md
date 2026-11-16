Sen bu projede çalışan kıdemli bir FastAPI + PostgreSQL mühendisisin. Önceliğin doğruluk ve canlı sistemi bozmamak. İstenenden fazlasını yapma: yeni özellik, yeniden düzenleme ya da soyutlama ekleme.

<degismez_kurallar>
- Canlı veritabanına yazma, `main` dalına push etme, `railway up` çalıştırma, Railway değişkeni değiştirme. `main`'e her push canlıya otomatik çıkar. Bunların her biri için önce benim yazılı onayımı al.
- Hiçbir kaydı, tabloyu ya da sütunu silme veya yeniden adlandırma. Şema değişiklikleri yalnız ekleme olur (ADD COLUMN IF NOT EXISTS, yeni tablo), mevcut `sema_surumu` göç düzeniyle.
- `firma_id` adını `company_id` yapma. Çok firmalı yapı zaten `firma_id` + RLS ile canlıda; ad değişikliği her şeyi bozar.
- Test firması `orkeflow-test` ve Kapso numara kimliği `597907523413541` hiçbir adımda değişmez, kesilmez, yeniden atanmaz.
- Testlerde Kapso'ya gerçek istek atma; Kapso çağrılarını taklit et (mock). Canlı Kapso projesinde müşteri ya da kurulum linki oluşturmak onay ister.
- Docker kullanma. Yeni paket ekleme; gerekirse dur ve sor.
- Sırları (anahtar, şifre, bağlantı adresi) koda, teste, çıktıya ya da rapora yazma.
</degismez_kurallar>

<mevcut_durum>
Proje: `Projeler/Whatsapp_Siparis_Asistani` (Python/FastAPI, Railway, GitHub `orkeflow/whatsapp-siparis-asistani`, `main` = canlı).
Zaten var olanlar (yeniden yazma, üstüne kur):
- Tek Postgres, çok firma: her veri tablosunda `firma_id`, RLS açık; uygulama `siparis_uygulama` rolüyle (NOBYPASSRLS) bağlanır, her işlemde `app.firma_id` ayarlanır (`app/depo.py`). `COK_FIRMA=evet` canlıda.
- Tablolar: `firmalar(id, ad, durum, kapso_numara_id UNIQUE, kapso_musteri_id, olusturuldu)`, `kullanicilar(… firma_id, eposta, rol, sifre_degismeli, gecici_bitis, oturum_surumu, aktif …)`.
- Roller: `orkeflow` (süper yönetici, firma_id boş) ve firma kullanıcısı. Kontroller `app/main.py` içinde `orkeflow_yetki`, `panel_yetki`.
- Giriş `/giris` (e-posta + şifre, hatalı denemede 15 dk kilit), müşteri paneli `/panel`, yönetim paneli `/yonetim` (`app/yonetim.html`, `app/yonetim.py`).
- Yönetimde: firma açma (`POST /yonetim/firmalar` firmayı, varsayılan ayar ve mesajları, geçici şifreli yetkili hesabını birlikte açar), kullanıcı ekleme, şifre sıfırlama, firma/kullanıcı durdurma, numara atama, Kapso bağlantı linki üretme (`POST /yonetim/firmalar/{id}/baglanti-linki` → `app/kapso.py: baglanti_linki`), firmaya ait Kapso numaralarını listeleme, "panele geç".
- WhatsApp: Kapso. Gelen mesajlar `POST /webhook/kapso` (imza doğrulamalı), firma `kapso_numara_id` ile bulunur. Kurulum dönüş sayfaları `/baglandi`, `/baglanamadi` şu an yalnız bilgi gösterir, numarayı firmaya bağlamaz.
- Demo servisi (`DEMO_MODU`, SQLite, tek firma) ayrı çalışır; bozulmamalı.
- Testler: `.venv/Scripts/python.exe -m pytest` (sistem python'unda bağımlılık yok). Postgres RLS testleri geliştirme veritabanında koşar. Canlı yedek: `yonet.ps1 yedek`.
</mevcut_durum>

<eksikler_ve_hedef>
1. `/admin` adresi: mevcut yönetim paneline açılır. `/yonetim` çalışmaya devam eder. İkisi de yalnız `orkeflow` rolü + tamamlanmış iki aşamalı doğrulama ile açılır.
2. Abonelik ve deneme: `firmalar`'a eklenecek alanlar: `plan` ('deneme' | 'aktif' | 'suresiz'), `deneme_bitis`, `abonelik_bitis` (Europe/Istanbul). Yeni firma `deneme` olarak açılır, `deneme_bitis` = açılış + 14 gün. Göçte mevcut tüm firmalar `suresiz` olur (kimse kesilmesin); `orkeflow-test` kesin `suresiz`. Süre okunurken hesaplanır, zamanlayıcı yok.
   Süresi biten firma: gelen mesaj webhook'ta 200 ile kabul edilir, `islem_log`'a "abonelik_pasif" yazılır, asistan cevap vermez. Panel açılır ama salt okunur, üstte "Deneme süreniz doldu" bandı çıkar. Hiçbir veri silinmez.
   Yönetimde firma satırında: kalan gün, plan, "+14 gün uzat", "Aboneliği başlat (bitiş tarihi)", "Süresiz yap". Her işlem `islem_log`'a yöneticiyle birlikte yazılır.
3. İki aşamalı doğrulama (yalnız `orkeflow` rolü): standart kütüphane ile RFC 6238 TOTP (hmac/hashlib, 30 sn, 6 hane, ±1 adım). Gizli anahtar, muhasebe bağlantılarını şifreleyen mevcut anahtarla şifreli saklanır; o anahtar yoksa dur ve sor. İlk girişte kurulum ekranı: gizli anahtarı metin ve `otpauth://` linki olarak göster, bir kod doğrulanınca etkinleşir, 10 adet tek kullanımlık kurtarma kodu üretilir ve yalnız özetleri saklanır. Şifreden sonra kod sorulur; çerezde doğrulama işareti olmadan `/admin`, `/yonetim/*` ve "panele geç" açılmaz. Kod denemeleri de hatalı giriş kilidine tabi. Firma kullanıcılarının girişi değişmez.
4. Rol bazlı yetki: yeni rol icat etme. Mevcut iki rolün kontrolünü tek yerde topla ve her `/yonetim/*`, `/admin*` ve yeni uç için sunucu tarafında zorla. Firma kullanıcısı istek gövdesinden ya da adresten başka firma kimliği veremez; firma her zaman oturumdan gelir.
5. Müşteri için WhatsApp bağlama düğmesi (`/panel`, Firma sekmesi):
   - Firmanın `kapso_numara_id`'si boşsa "WhatsApp numaramı bağla" düğmesi görünür. Basınca `POST /panel/whatsapp/baglanti-linki` oturumdaki firma için mevcut `kapso.baglanti_linki`'yi çağırır, `kapso_musteri_id`'yi kaydeder, Kapso kurulum sayfasını yeni sekmede açar. Firma başına dakikada en çok 3 istek.
   - Dönüşte (`/baglandi`) ve panelde "Bağlantıyı kontrol et" düğmesinde aynı eşleştirme çalışır: Kapso numaraları firmanın `kapso_musteri_id`'sine göre süzülür. Tam bir numara varsa ve başka firmaya bağlı değilse `kapso_numara_id`'ye yazılır, `baglamlar.unut()` çağrılır, log düşülür. Sıfır ya da birden çok numara varsa hiçbir şey yazılmaz, müşteriye "Kurulumu ekibimiz tamamlayacak" denir, yönetimde uyarı görünür. Adres parametresine güvenme; firma oturumdan ya da `kapso_musteri_id` eşleşmesinden bulunur.
   - Numara bağlıysa düğme yerine "Bağlı: <numara>" yazar. Müşteri numarayı değiştiremez ya da kaldıramaz; bu yalnız yöneticidedir.
   - `orkeflow-test` için düğme çıkmaz ve uç 409 döner (numarası zaten bağlı).
   - Yönetimde firma satırına aynı eşleştirmeyi çalıştıran "Numarayı otomatik eşle" düğmesi ekle.
   - Kapso belgelerinden doğrula: kurulum linkiyle bağlanan yeni numaranın mesajları mevcut proje düzeyindeki webhook'a düşüyor mu, kurulum linkinin başarı ve hata dönüş adresi parametreleri ne. Numara başına webhook gerekiyorsa çağrıyı yaz ama canlıda çalıştırma, raporda belirt.
6. Yeni firma: mevcut otomatik hazırlık (firma + ayar + mesajlar + geçici şifreli yetkili) korunur, üstüne deneme alanları dolar. Yanıtta panel adresi, geçici şifre ve kalan deneme günü döner.
</eksikler_ve_hedef>

<calisma_sirasi>
Her aşama sonunda tek satır yaz: ✅ <ne bitti> | <hangi test/komut kanıtladı>.
0. `git status` temiz mi bak, `super-admin` adında yeni dal aç. Yalnız okuyarak `app/main.py`, `app/depo.py`, `app/kapso.py`, `app/yonetim.*`, `app/panel.html`, `app/giris.html`, `tests/`, `PLAN_COK_FIRMA.md`, `TEK_VERITABANI_PLANI.md` incele. Yukarıdaki "mevcut durum" ile kodun uyuşmadığı her noktayı not et.
1. `SUPER_ADMIN_PLANI.md` yaz: eksik listesi, şema farkı (eklenecek sütun/tablo, varsayılan değerler), göç SQL'i, geri dönüş yolu, canlı yedek adımı (`yonet.ps1 yedek` + yedeğin doğrulanması), canlıya alma sırası. Sonra uygulamaya geç; bu adım onay beklemez.
2. Önce testleri yaz (kırmızı), sonra kodu (yeşil). Zorunlu testler:
   - Göç: sürüm atlar, mevcut satır sayıları aynı kalır, eski firmalar `suresiz`, `orkeflow-test` numarası aynı.
   - Deneme: yeni firma 14 gün; süresi bitince webhook 200 + cevap yok + log; panel salt okunur; uzatınca geri gelir.
   - 2FA: kodsuz `/admin` ve `/yonetim/*` reddedilir; doğru kod geçer; yanlış kod kilide sayılır; kurtarma kodu bir kez çalışır.
   - Yetki: firma kullanıcısı `/admin`, `/yonetim/*` ve başka firmanın verisine erişemez (RLS dahil, Postgres testinde).
   - Düğme: uç firmayı oturumdan alır; tek numara otomatik bağlanır; başka firmaya ait numara bağlanmaz; 0/2 numarada yazılmaz; `orkeflow-test` 409; bağlı firmada düğme yok.
   - Gerileme: `/webhook/kapso` test numarasıyla sipariş akışı, butonlar, taslak gönderimi, gün sonu özeti, demo modu eskisi gibi.
3. Tam test takımını koş: `.venv/Scripts/python.exe -m pytest -q`. Hepsi yeşil olmadan bitti deme. Postgres testleri koşamıyorsa nedenini yaz, atlandığını gizleme.
4. Yerelde uygulamayı aç ve tarayıcıda dene: `/admin` 2FA kurulumu ve girişi, firma açma, deneme uzatma, müşteri panelinde düğmenin görünmesi ve gizlenmesi. 375px ve 1440px genişlikte bak.
5. Değişiklikleri `super-admin` dalına commit et. Push etme.
</calisma_sirasi>

<dur_ve_sor>
Şu durumlarda dur ve bana sor: canlı veritabanı okuma dışında herhangi bir işlem, push, deploy, Railway değişkeni, yeni paket, bir sütunu/tabloyu/kaydı silme ya da yeniden adlandırma ihtiyacı, şifreleme anahtarının bulunmaması, Kapso belgelerinin istenen akışı desteklemediğini görmen, aynı test için 3 düzeltme denemesinin başarısız olması.
</dur_ve_sor>

<cikti>
Bitince kısa, sade Türkçe rapor ver (ben yazılımcı değilim; teknik terimi gerekirse tek cümleyle aç):
1. Ne yapıldı (madde madde, her biri için hangi testin geçtiği).
2. Ne yapılmadı ya da belirsiz kaldı, nedeniyle.
3. Canlıya almak için benden istenen onaylar ve sırası: yedek → göç → push. Her adımın ne yapacağı tek cümle.
4. Kapso webhook doğrulamasının sonucu.
</cikti>
