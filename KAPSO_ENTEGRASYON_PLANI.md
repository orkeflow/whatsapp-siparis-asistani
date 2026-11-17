# Kapso WhatsApp bağlantısı ve External ID: durum ve plan (2026-11-17)

Yalnız okuma yapıldı: kod, Kapso belgeleri, Kapso'da müşteri ve numara listesi, canlı `firmalar` tablosu (salt okunur işlem).
Canlıda hiçbir şey değişmedi.

**Durum (2026-11-17):** A-G yapıldı, dal `kapso-baglanti`, canlıya alınmadı. Testler: 167 geçti, 9 atlandı (Postgres, canlı
sunucu onayı ister). Proje webhook'u yönetim ekranındaki "Kapso bağlantı haberlerini aç" düğmesiyle kurulur
(`POST /yonetim/kapso/olay-bildirimi`, canlının kendi anahtarlarıyla; tekrar basmak yeni kayıt açmaz). Panel durum alanı
`whatsapp_hat.baglanti` ('bagli' | 'koptu'); `durum` adı eşleme sonucuna ayrıldı.

## Mevcut durum

### Zaten doğru çalışan
| Konu | Nasıl |
|---|---|
| "WhatsApp numaramı bağla" düğmesi | `POST /panel/whatsapp/baglanti-linki`, firma oturumdan gelir, test firmasında ve bağlı firmada 409, dakikada 3 link |
| İki bağlantı türü | Kurulum linki `allowed_connection_types: ["coexistence", "dedicated"]` ile açılıyor; Kapso sayfası ikisini de sunuyor |
| Firma başına tek Kapso müşterisi | `external_customer_id` = firma kimliği (`firmalar.id`). Önce bu kimlikle aranıyor, yoksa açılıyor; `kapso_musteri_id` firmaya yazılıyor |
| Mesajın doğru firmaya düşmesi | Gelen mesajdaki `phone_number_id` → `firmalar.kapso_numara_id` (UNIQUE). Tanınmayan numara işlenmez, `bilinmeyen_numara` olarak loglanır. Veri RLS ile ayrık |
| Numara eşleme | `_numara_esle`: müşteri kaydında tek numara varsa ve başka firmada değilse önce numaraya mesaj webhook'u kurulur, sonra firmaya yazılır |
| Anahtarlar | `KAPSO_API_KEY` ve webhook gizli anahtarı yalnız sunucuda; imza `X-Webhook-Signature` ile doğrulanıyor |

### Canlı veri
| Firma | Plan | Kapso müşterisi | External ID | Numara |
|---|---|---|---|---|
| orkeflow-test (Orkeflow Test) | süresiz | 9a354a43… (eşleşiyor) | orkeflow-test | 597907523413541 (sandbox). Kapso'da bu numara hiçbir müşteriye bağlı değil; sandbox için normal, dokunulmayacak |
| aygun-gida (Aygun Gıda) | deneme | 51857054… (eşleşiyor) | aygun-gida | yok. Link üretilmiş, bağlantı tamamlanmamış |

Kapso'da firması olmayan iki eski müşteri kaydı var: "Ornek Toptanci (deneme)" ve "Default customer". Silinmeyecek; eşlemeye girmezler.

## Tespit edilen eksikler

1. **WABA ID kaydedilmiyor.** Kapso numara kaydında `business_account_id` var, firmaya yazılmıyor. Bağlantı türü (`is_coexistence`) de saklanmıyor.
2. **Bağlantı haberini sunucu almıyor.** Eşleme yalnız müşteri aynı tarayıcıda `/baglandi` sayfasına dönerse ya da "Bağlantıyı kontrol et"e basarsa çalışıyor. Kapso'nun proje düzeyindeki `whatsapp.phone_number.created` olayı (`customer.id`, `customer.external_id`, `phone_number_id` taşır) kullanılmıyor; projede böyle bir webhook yok.
3. **Dönüş sayfası Kapso'nun bilgisini okumuyor.** Kapso artık belgelemiş: başarıda `setup_link_id, status, phone_number_id, business_account_id, display_phone_number`, hatada `setup_link_id, error_code`. Hata sayfası nedeni göstermiyor.
4. **Kopma görülmüyor.** Numara Kapso'da silinir, kopar ya da yeniden bağlanırsa (`whatsapp.phone_number.deleted / disconnected / reconnected`) panel hala "Bağlı" der.
5. **Kopmuş bağlantı için yeniden bağlama yok.** Kapso `reconnect_phone_number` ile aynı numarayı yeniden yetkilendirmeyi destekliyor.
6. **Yöneticinin elle numara bağlama aracı** numaraya mesaj webhook'u kurmuyor ve numaranın o firmanın Kapso müşterisine ait olduğunu denetlemiyor.
7. **External ID çift kayıt koruması zayıf.** Kayıtlı `kapso_musteri_id` varken yine aranıyor; Kapso'da aynı External ID ile birden çok müşteri çıkarsa ilki sessizce seçiliyor.
8. Kapso kurulum sayfasında Türkçe yok (desteklenen: en, es, pt, hi, id, ar). İngilizce kalır; panelde düğmenin altına kısa Türkçe açıklama eklenir.

## Önerilen değişiklikler

### A. Şema sürüm 4 (yalnız ekleme)
```sql
ALTER TABLE firmalar ADD COLUMN kapso_waba_id TEXT;
ALTER TABLE firmalar ADD COLUMN baglanti_turu TEXT;      -- 'coexistence' | 'dedicated' | 'sandbox'
ALTER TABLE firmalar ADD COLUMN baglanti_durumu TEXT;    -- 'bagli' | 'koptu' | NULL
ALTER TABLE firmalar ADD COLUMN baglanti_tarihi TEXT;
```
Göçte `orkeflow-test` için yalnız boş alanlar doldurulur (`kapso_waba_id` = 2102230076919824, `baglanti_turu` = sandbox, `baglanti_durumu` = bagli). Numarası yazılmaz.

### B. External ID ve tek müşteri kuralı (`app/kapso.py: baglanti_linki`)
- Firmada `kapso_musteri_id` varsa önce o kayıt okunur; `external_customer_id` firma kimliğiyle tutuyorsa kullanılır.
- Yoksa External ID ile aranır. Tek kayıt: kullanılır. Birden çok kayıt: yeni kayıt açılmaz, link üretilmez, yöneticiye "Kapso'da çift müşteri" uyarısı.
- Kayıt yoksa açılır. Firma kimliği ile Kapso müşteri kimliği arasındaki bağ böylece tek yönlü ve denetli olur.

### C. Sunucunun bağlantı haberini alması (yeni uç `POST /webhook/kapso/proje`)
- İmza aynı yöntemle doğrulanır.
- `whatsapp.phone_number.created` / `reconnected`: firma `customer.external_id` ile bulunur ve `customer.id` firmadaki `kapso_musteri_id` ile birebir tutmalı; tutmazsa hiçbir şey yazılmaz, loglanır. Tutarsa mevcut `_numara_esle` çalışır.
- `deleted` / `disconnected` / `offboarded`: firmanın numarası silinmez; `baglanti_durumu = koptu` yazılır, panelde uyarı çıkar.
- Kapso'da bir kez proje webhook'u açılması gerekir (canlı değişiklik, onay ister).

### D. Eşlemede WABA ID ve tür
`_numara_esle` numara kaydından `business_account_id` → `kapso_waba_id`, `is_coexistence` → `baglanti_turu`, tarih ve durum yazar. Dönüş sayfasındaki `phone_number_id` yalnız ipucu: numara Kapso'dan okunup firmanın müşterisine ait olduğu doğrulanmadan yazılmaz.

### E. Panel
- Bağlıysa: numara, tür ("WhatsApp Business uygulamasıyla birlikte" / "Yalnız sisteme ayrılmış numara"), bağlanma tarihi.
- Koptuysa: "Bağlantı koptu" + "Yeniden bağla" (aynı numara için `reconnect_phone_number` linki).
- Bağlı değilse: mevcut düğme + iki türü anlatan iki satır. Seçimi Kapso sayfası yaptırır; tek düğme kalır.
- `/baglanamadi` Kapso hata koduna göre Türkçe neden gösterir ve "Tekrar dene" der.

### F. Güvenli yeniden deneme
- Webhook kurulumu ya da Kapso erişimi başarısızsa numara yazılmaz, durum "tekrar deneniyor" olur; "Bağlantıyı kontrol et" ve proje olayının Kapso tarafı tekrarları (10 sn, 40 sn) aynı işi güvenle yeniden yapar. Her adım tekrar çalıştırılınca aynı sonucu verir (aynı adreste webhook varsa yenisi açılmaz).
- Yöneticinin elle bağlama aracı da aynı denetimden geçer ve webhook kurar.

### G. Testler (Kapso taklitle, gerçek istek yok)
- External ID: kayıtlı müşteri yeniden kullanılır; çift müşteri varsa link üretilmez; yanlış External ID'li kayıt kullanılmaz.
- Proje olayı: doğru firmaya yazar; External ID ya da müşteri kimliği tutmazsa yazmaz; imzasız olay 401; aynı olay iki kez gelirse sonuç değişmez.
- WABA ID ve tür kaydı; kopma ve yeniden bağlanma.
- İzolasyon: iki firma (test firması ve Aygün benzeri), her numaranın mesajı yalnız kendi firmasına; Postgres RLS testinde de.
- Gerileme: test firmasının numarası ve sipariş akışı aynı; demo modu aynı.

## Canlıya alma sırası (her adım ayrı onayla)
1. Canlı yedek ve doğrulama.
2. İsteğe bağlı: yedeği geçici veritabanında sürüm 4'e taşıyan prova.
3. Kod canlıya; açılışta sürüm 4 göçü.
4. Kapso'da proje webhook'unu açmak (`whatsapp.phone_number.created`, `deleted`, `disconnected`, `reconnected`, `offboarded`).
5. Aygün Gıda ile gerçek deneme: panelden link, numara bağlama, mesajın yalnız Aygün paneline düştüğünün ve test hattının çalışmaya devam ettiğinin kontrolü.

## Bilinen sınırlar
- Kapso aynı External ID ile ikinci müşteri açılmasını engellemiyor (belgede kural yok); koruma bizim tarafımızda.
- Yeni link üretmek eski linki iptal ediyor mu belgede yazmıyor; dakikada 3 sınırı korunur.
- Kapso kurulum sayfası Türkçe değil.
