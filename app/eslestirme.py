"""Serbest sipariş metnini satırlara böler, miktar/birim/ürün çıkarır ve ürün listesiyle eşleştirir.

Kural: emin olunmayan eşleşmede tahmin yapılmaz, aday listesi döner.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

# --- Metin normalizasyonu -------------------------------------------------

_TR_KUCUK = str.maketrans({"I": "ı", "İ": "i"})
_TR_ASCII = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u"})


def normalize(metin: str) -> str:
    """Küçük harf, Türkçe karakterleri sadeleştir, noktalama temizle."""
    m = (metin or "").translate(_TR_KUCUK).lower().translate(_TR_ASCII)
    # binlik ayırıcı: "1.000 koli" -> 1000 (noktadan sonra tam üç rakam); "1.5", "3,5" ondalık kalır
    m = re.sub(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+)(?![.,]?\d)", lambda x: x.group(1).replace(".", ""), m)
    m = re.sub(r"(?<=\d),(?=\d)", ".", m)  # 2,5 -> 2.5
    m = re.sub(r"[^a-z0-9.\s]", " ", m)
    m = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", m)
    return re.sub(r"\s+", " ", m).strip()


# --- Birimler ---------------------------------------------------------------

BIRIM_ESLERI: dict[str, str] = {
    "koli": "koli", "kl": "koli", "kol": "koli", "kli": "koli", "koliy": "koli", "koliye": "koli", "kolli": "koli",
    "koly": "koli", "koliler": "koli",
    "adet": "adet", "ad": "adet", "adt": "adet", "ade": "adet", "tane": "adet", "tn": "adet", "tne": "adet", "adetler": "adet",
    "kg": "kg", "kilo": "kg", "kilogram": "kg", "kgr": "kg", "kilogr": "kg", "kgm": "kg",
    "kasa": "kasa", "ks": "kasa", "kasaa": "kasa", "kasalar": "kasa",
    "paket": "paket", "pk": "paket", "pkt": "paket", "pak": "paket", "paketler": "paket",
    "cuval": "cuval", "cvl": "cuval", "cuvallar": "cuval",
    "teneke": "teneke", "tnk": "teneke", "tenekeler": "teneke",
    "bidon": "bidon", "bdn": "bidon", "bidonlar": "bidon",
    # ölçüler: ürün ölçüyle satılmıyorsa bayiye sorulur (dönüşüm tablosu yok)
    "l": "l", "lt": "l", "ltr": "l", "litre": "l",
    "g": "g", "gr": "g", "gram": "g",
}
OLCU_BIRIMLERI = {"kg", "l", "g"}   # ölçü: ondalık olabilir, aynı satırda ambalajla geçerse ürünün boyutudur
# "1 litrelik", "5 kiloluk", "500 gramlık", "1lt'lik": ürünün boyutu, sipariş miktarı değil
BOYUT_KELIMELERI = {"litrelik": "l", "ltlik": "l", "litrelk": "l", "kiloluk": "kg", "kgluk": "kg", "kgl": "kg",
                    "gramlik": "g", "grlik": "g", "gramlk": "g"}
_BOYUT_EKI = {"lik", "luk", "lk"}

_BIRLER = {"sifir": 0, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
_ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70, "seksen": 80, "doksan": 90}
_SAYI_PARCALARI = {**_BIRLER, **_ONLAR, "yuz": 100, "bin": 1000, "bucuk": 0.5, "yarim": 0.5}
SAYI_KELIMELERI = _SAYI_PARCALARI   # geriye dönük ad

_SAYI = r"(\d+(?:\.\d+)?)"

# Sipariş dışı kelimeler: ürün adı sanılmasın diye satırdan atılır.
DOLGU_KELIMELERI = {
    "urunu", "urun", "tane", "lazim", "istiyorum", "isterim", "gonder", "gonderin", "gonderir", "misiniz", "musunuz",
    "misin", "musun", "yolla", "yollar", "yollarmisin", "rica", "ederim", "lutfen", "da", "de", "ayrica", "bir", "birde",
    "siparis", "siparisim", "siparisimiz", "asagidaki", "gibi", "merhaba", "merhabalar", "selam", "selamlar", "slm", "mrb",
    "mrhb", "sa", "iyi", "gunler", "calismalar", "kolay", "gelsin", "tesekkurler", "tesekkur", "sagol", "sagolun", "abi",
    "abla", "hocam", "usta", "bey", "hanim", "hayirli", "isler", "bugun", "yarin", "icin", "olsun", "acil", "bize", "bana",
    "ile", "tamam", "evet", "ok", "okey", "olur", "peki", "tmm", "ekle", "ekler", "ekleyin", "eklermisin", "kardesim",
    "kanka", "reis", "patron", "efendim", "ayni", "zamanda", "yaz", "yazar", "yazin", "atar", "at", "getir", "getirin",
    "verir", "ver", "verin", "alalim", "alayim", "almak", "istiyoruz",
}

_UZUN_BIRIMLER = ("paket", "cuval", "teneke", "bidon", "kilogram")


def birim_bul(kelime: str) -> str | None:
    if kelime in BIRIM_ESLERI:
        return BIRIM_ESLERI[kelime]
    # yalnız uzun birim adlarının yazım hatası ("pakett", "cuvall"); kısa adlarda bulanık eşleşme ürün adını yutar
    # ("kaşar" -> kasa, "kola" -> koli, "adem" -> adet), bunlar için yazım hataları sözlükte tek tek durur
    if len(kelime) >= 5:
        for aday in _UZUN_BIRIMLER:
            if fuzz.ratio(kelime, aday) >= 85:
                return BIRIM_ESLERI.get(aday, aday)
    return None


# --- Sayı kelimeleri --------------------------------------------------------

def _sayi_parcala(k: str) -> list[str] | None:
    """"onbes" -> ["on", "bes"]; kelime tamamen sayı parçalarından oluşmuyorsa None."""
    if k in _SAYI_PARCALARI:
        return [k]
    for parca in sorted(_SAYI_PARCALARI, key=len, reverse=True):
        if k.startswith(parca) and len(k) > len(parca):
            kalan = _sayi_parcala(k[len(parca):])
            if kalan:
                return [parca, *kalan]
    return None


def _parcalari_topla(parcalar: list[str]) -> float:
    toplam, simdiki, kesir = 0.0, 0.0, 0.0
    for p in parcalar:
        if p in ("bucuk", "yarim"):
            kesir = 0.5
        elif p == "yuz":
            simdiki = (simdiki or 1) * 100
        elif p == "bin":
            toplam += (simdiki or 1) * 1000
            simdiki = 0
        else:
            simdiki += _SAYI_PARCALARI[p]
    return toplam + simdiki + kesir


def _sayi_kelimelerini_cevir(kelimeler: list[str]) -> list[str]:
    """Miktar yerindeki sayı kelimelerini rakama çevirir ("on iki koli" -> "12 koli", "bir buçuk kilo" -> "1.5 kilo").
    Ürün adının içindeki kelimeye dokunulmaz ("yüz kremi 3 koli"): yalnız birimden önce, ya da satırda başka rakam
    yokken satır başında/sonunda çevrilir."""
    rakam_var = any(re.fullmatch(_SAYI, k) for k in kelimeler)
    sonuc, i = [], 0
    while i < len(kelimeler):
        j, parcalar = i, []
        while j < len(kelimeler):
            p = _sayi_parcala(kelimeler[j])
            if not p:
                break
            parcalar += p
            j += 1
        # rakamdan sonra gelen "buçuk": "5 buçuk kilo" -> 5.5
        if not parcalar and re.fullmatch(_SAYI, kelimeler[i]) and i + 1 < len(kelimeler) and kelimeler[i + 1] == "bucuk":
            sonuc.append(f"{float(kelimeler[i]) + 0.5:g}")
            i += 2
            continue
        if not parcalar or set(parcalar) <= {"bucuk"}:
            sonuc.append(kelimeler[i])
            i += 1
            continue
        sonraki = kelimeler[j] if j < len(kelimeler) else ""
        birimden_once = bool(sonraki) and (birim_bul(sonraki) is not None or sonraki in BOYUT_KELIMELERI
                                           or sonraki in ("duzine", "daha"))
        basta_sonda = not rakam_var and (i == 0 or j == len(kelimeler)) and len(kelimeler) > (j - i)
        tek_bir = parcalar == ["bir"] and not birimden_once   # "bir de", "bir şey": sayı değil
        if (birimden_once or basta_sonda) and not tek_bir:
            sonuc.append(f"{_parcalari_topla(parcalar):g}")
        else:
            sonuc += kelimeler[i:j]
        i = j
    return sonuc


# --- Satır ayrıştırma -------------------------------------------------------

@dataclass
class Satir:
    ham: str
    miktar: float | None = None
    birim: str | None = None
    urun_metni: str = ""
    eksi: bool = False          # bayi eksi miktar yazdı ("-5 adet"): kabul edilmez, sorulur


# Ambalaj ya da ölçü + sayı çiftleri: aralarında ürün adı olan birden çok çift varsa satırda birden çok kalem vardır.
# ("un 50 kg 10 çuval" gibi yan yana çiftler tek kalemdir: biri ürünün boyutu, biri miktar.)
_SAYI_YAZISI = (r"(?:\d+(?:[.,]\d+)?|\b(?:bir|iki|[üu][çc]|d[öo]rt|be[şs]|alt[ıi]|yedi|sekiz|dokuz|on|yirmi|otuz|k[ıi]rk"
                r"|elli|y[üu]z)\b)")
_BIRIM_YAZISI = (r"(?:koli|kl|kasa|ks|[cç]uval|[cç]vl|paket|pkt|pk|adet|ad|tane|teneke|bidon|kg|kilo|lt|litre|l|gr|gram|g)"
                 r"\b(?!\s*'?\s*l[iıuü]k)")
_CIFT = re.compile(_SAYI_YAZISI + r"\s*" + _BIRIM_YAZISI, re.IGNORECASE)


def _birim_yazisi(cift: str) -> str | None:
    kelime = normalize(re.sub(_SAYI_YAZISI, " ", cift, count=1, flags=re.IGNORECASE)).split()
    return BIRIM_ESLERI.get(kelime[0]) if kelime else None


def _dolgu_mu(metin: str) -> bool:
    """Metinde ürün kelimesi yok (boş ya da "slm abi", "gönderir misin" gibi dolgu)."""
    return all(k in DOLGU_KELIMELERI for k in normalize(metin).split())


def _coklu_kalemi_bol(parca: str) -> list[str]:
    """Bir satırdaki birden çok kalemi böler. Miktar önde ("5 koli X 3 koli Y") ya da sonda ("X 5 koli Y 3 koli") olabilir.
    Ambalajlı miktarın yanındaki ölçü ürünün boyutudur ("2 koli ayçiçek yağı 5 lt", "un 50 kg 10 çuval"), ayrı kalem değil;
    miktar da ölçüyse her ölçü yeni kalemdir ("5kg pirinç 10kg bulgur")."""
    ciftler = list(_CIFT.finditer(parca))
    if len(ciftler) < 2:
        return [parca]
    olcu = [_birim_yazisi(c.group(0)) in OLCU_BIRIMLERI for c in ciftler]
    arada = [bool(parca[ciftler[i - 1].end():ciftler[i].start()].strip(" ,.-")) for i in range(1, len(ciftler))]
    bas_bos, son_bos = _dolgu_mu(parca[:ciftler[0].start()]), _dolgu_mu(parca[ciftler[-1].end():])
    onde = bas_bos or not son_bos
    if bas_bos and son_bos and olcu[0] and not olcu[-1]:   # "50 kg un 10 çuval": baştaki ölçü boyut, miktar sonda
        onde = False
    kesimler = []
    if onde:
        miktar_olcu, onceki_boyut = olcu[0], False
        for i in range(1, len(ciftler)):
            if arada[i - 1]:
                if not olcu[i] or miktar_olcu:            # yeni kalemin miktarı
                    kesimler.append(ciftler[i].start())
                    miktar_olcu, onceki_boyut = olcu[i], False
                else:                                      # ambalajlı kalemin boyutu
                    onceki_boyut = True
            elif onceki_boyut and not olcu[i]:             # "... yağı 5 lt 3 koli spagetti"
                kesimler.append(ciftler[i].start())
                miktar_olcu, onceki_boyut = False, False
    else:
        # satır başındaki ölçü sonraki ambalajlı kalemin boyutudur ("50 kg un 10 çuval")
        kesimler = [ciftler[i].end() for i in range(len(ciftler) - 1)
                    if arada[i] and not (i == 0 and bas_bos and olcu[0] and not olcu[1])]
    if not kesimler:
        return [parca]
    sonuc, onceki = [], 0
    for k in kesimler:
        sonuc.append(parca[onceki:k]); onceki = k
    sonuc.append(parca[onceki:])
    return sonuc


def satirlara_bol(metin: str) -> list[str]:
    parcalar = re.split(r"\n|;|\+|(?<!\d),|,(?!\d)|[.!?]\s+|\s+ve\s+|\s+bir de\s+", metin or "", flags=re.IGNORECASE)
    sonuc = []
    for p in parcalar:
        for q in _coklu_kalemi_bol(p or ""):
            eksi = re.match(r"\s*-\d", q)          # "-5 adet süt" eksi miktardır; "- 5 koli" madde işaretidir
            q = q.strip(" -•*.\t")
            if q:
                sonuc.append("-" + q if eksi else q)
    return sonuc


def satiri_coz(ham: str) -> Satir:
    """'5 koli ayçiçek yağı' -> miktar=5, birim=koli, urun_metni='aycicek yagi'."""
    s = Satir(ham=ham)
    s.eksi = bool(re.search(r"(?:^|[\s(:])-\s?\d", ham or "")) or bool(re.search(r"\beksi\s+\d", normalize(ham)))
    m = normalize(ham)
    # 5koli -> 5 koli, x5 -> 5
    m = re.sub(r"(\d)([a-z])", r"\1 \2", m)
    m = re.sub(r"\bx\s*(\d)", r"\1", m)
    m = re.sub(r"(\d)\s*x\b", r"\1", m)
    kelimeler = [k for k in m.split() if k != "eksi"]
    kelimeler = _sayi_kelimelerini_cevir(kelimeler)

    # ürünün boyutu ("1 litrelik", "1 lt lik"): miktar sayılmaz, ürün metnine "1 l" olarak kalır
    boyutlu: list[str] = []
    i = 0
    while i < len(kelimeler):
        k = kelimeler[i]
        if re.fullmatch(_SAYI, k) and i + 1 < len(kelimeler) and kelimeler[i + 1] in BOYUT_KELIMELERI:
            boyutlu += [k, "@" + BOYUT_KELIMELERI[kelimeler[i + 1]]]; i += 2; continue
        if (re.fullmatch(_SAYI, k) and i + 2 < len(kelimeler) and BIRIM_ESLERI.get(kelimeler[i + 1]) in OLCU_BIRIMLERI
                and kelimeler[i + 2] in _BOYUT_EKI):
            boyutlu += [k, "@" + BIRIM_ESLERI[kelimeler[i + 1]]]; i += 3; continue
        boyutlu.append(k); i += 1
    kelimeler = boyutlu

    kullanilan: set[int] = set()
    # 1) sayı + birim çiftleri: ambalaj varsa miktar odur (yanındaki ölçü ürünün boyutudur), yoksa ilk ölçü
    ciftler = []
    for i in range(len(kelimeler) - 1):
        if re.fullmatch(_SAYI, kelimeler[i]):
            if kelimeler[i + 1] == "duzine":
                ciftler.append((i, float(kelimeler[i]) * 12, "adet"))
                continue
            b = birim_bul(kelimeler[i + 1])
            if b:
                ciftler.append((i, float(kelimeler[i]), b))
    if ciftler:
        ambalaj = [c for c in ciftler if c[2] not in OLCU_BIRIMLERI]
        i, s.miktar, s.birim = (ambalaj or ciftler)[0]
        kullanilan |= {i, i + 1}
    # 2) birim yok: başta ya da sonda yalnız sayı
    if s.miktar is None and kelimeler:
        if re.fullmatch(_SAYI, kelimeler[0]) and len(kelimeler) > 1:
            s.miktar = float(kelimeler[0]); kullanilan.add(0)
        elif re.fullmatch(_SAYI, kelimeler[-1]) and len(kelimeler) > 1:
            s.miktar = float(kelimeler[-1]); kullanilan.add(len(kelimeler) - 1)
    # 3) sayı yok ama birim var ("koli domates")
    if s.birim is None:
        for i, k in enumerate(kelimeler):
            if i not in kullanilan and k in BIRIM_ESLERI and BIRIM_ESLERI[k] not in OLCU_BIRIMLERI and len(kelimeler) > 1:
                s.birim = BIRIM_ESLERI[k]; kullanilan.add(i)
                break
    if s.eksi and s.miktar is not None:
        s.miktar = -abs(s.miktar)
    dolgu = DOLGU_KELIMELERI
    s.urun_metni = " ".join(k.lstrip("@") for i, k in enumerate(kelimeler) if i not in kullanilan and k not in dolgu).strip()
    return s


# --- Ürün eşleştirme --------------------------------------------------------

ESIK_KESIN = 86      # bu skorun üstü ve rakipten yeterince ayrıksa kesin eşleşme
ESIK_FARK = 8        # en iyi ile ikinci arasındaki en az fark
ESIK_ADAY = 55       # bu skorun altındaki ürünler aday olarak bile gösterilmez


@dataclass
class Eslesme:
    durum: str                       # "kesin" | "belirsiz" | "bulunamadi"
    urun: dict | None = None
    adaylar: list[dict] = field(default_factory=list)
    skor: float = 0
    guclu: bool = False              # en iyi adayın eşleşmesi tarifin tamamını karşılıyor mu


def _urun_adlari(urun: dict) -> list[str]:
    adlar = [urun.get("ad", ""), urun.get("kod", "")]
    adlar += [e for e in str(urun.get("es_anlamlilar", "")).split(",")]
    return [normalize(a) for a in adlar if a and a.strip()]


_KELIME_ESLERI = {"lt": "l", "litre": "l", "ltr": "l", "gr": "g", "gram": "g", "kilo": "kg", "kgr": "kg",
                  **BOYUT_KELIMELERI}   # yapay zekanın aranan'ında "5 litrelik yağ" kalabilir
_OLCU_KELIMELERI = {"l", "g", "kg", "ml", "cl"}


def _sadelestir(metin: str) -> str:
    metin = re.sub(r"(\d)([a-z])", r"\1 \2", metin)
    return " ".join(_KELIME_ESLERI.get(k, k) for k in metin.split())


def _icerik(kelimeler: list[str]) -> list[str]:
    """Sayı ve ölçü dışındaki kelimeler (ürünü tarif eden kısım)."""
    return [k for k in kelimeler if not re.fullmatch(_SAYI, k) and k not in _OLCU_KELIMELERI]


def _skor(sorgu: str, ad: str) -> tuple[float, bool]:
    """(benzerlik, güçlü_mü). Güçlü olmayan eşleşme kesin sayılmaz, bayiye seçenek sorulur."""
    sorgu, ad = _sadelestir(sorgu), _sadelestir(ad)
    if not sorgu or not ad:
        return 0, False
    # sorguda ve adda sayı varsa ama hiçbiri tutmuyorsa (1 L / 5 L) büyük ceza
    s_sayi = {k for k in sorgu.split() if re.fullmatch(_SAYI, k)}
    a_sayi = {k for k in ad.split() if re.fullmatch(_SAYI, k)}
    ceza = 30 if (s_sayi and a_sayi and not (s_sayi & a_sayi)) else 0
    skor, guclu = _ham_skor(sorgu, ad)
    return max(0, skor - ceza), guclu and not ceza


def _ham_skor(sorgu: str, ad: str) -> tuple[float, bool]:
    if sorgu == ad:
        return 100, True
    # kısaltma: sorgudaki her kelime adda bir kelimenin başı mı? ("ayc yag" ~ "aycicek yagi")
    sk, ak = sorgu.split(), ad.split()
    onek = all(any(a.startswith(k) for a in ak) for k in sk if not k.replace(".", "").isdigit())
    sayilar_uyumlu = all(k in ak or any(k in a for a in ak) for k in sk if k.replace(".", "").isdigit())
    onek_skor = 92 if (onek and sayilar_uyumlu and len(sorgu) >= 3) else 0
    sirali, oran = fuzz.token_sort_ratio(sorgu, ad), fuzz.ratio(sorgu, ad)
    # ad tarifin içinde kalıyorsa ("domates salçası 830" içinde "domates") tarifteki fazla kelimeler başka ürünü
    # anlatıyor demektir: kelime kümesi benzerliği daha az sayılır
    kume_kat = 0.95 if len(sk) <= len(ak) else 0.85
    skor = max(onek_skor, sirali, fuzz.token_set_ratio(sorgu, ad) * kume_kat, oran)
    s_icerik, a_icerik = _icerik(sk), _icerik(ak)
    # tek kelimelik tarif ("zeytin") yalnız adın tek tarif kelimesiyle aynıysa kesin olabilir: "zeytin" ->
    # "Zeytinyağı" ya da "un" -> "Un 50 kg" yanında başka un varken tahmin yapılmaz
    if len(s_icerik) <= 1:
        guclu = bool(s_icerik) and a_icerik == s_icerik
    else:
        guclu = max(sirali, oran) >= ESIK_KESIN or onek_skor > 0
    return skor, guclu


BIRIM_BONUS = 5      # yazılan birim ürünün satış birimiyle aynıysa

# Türkçe hal ekleri: "spagettiyi", "yağı", "şekerden" eşleştirmede eki atılmış haliyle de denenir
_EKLER = ("ndan", "nden", "dan", "den", "tan", "ten", "yi", "yu", "ya", "ye", "ni", "nu", "i", "u", "a", "e")


def ek_at(kelime: str) -> str:
    for ek in _EKLER:
        if kelime.endswith(ek) and len(kelime) - len(ek) >= 3 and not kelime.isdigit():
            return kelime[:-len(ek)]
    return kelime


def urun_birimi(urun: dict) -> str:
    b = normalize(str(urun.get("birim", "")))
    return BIRIM_ESLERI.get(b, b)


def urun_eslestir(urun_metni: str, urunler: list[dict], birim: str | None = None) -> Eslesme:
    sorgu = normalize(urun_metni)
    if not sorgu:
        return Eslesme(durum="bulunamadi")
    sorgular = {sorgu, " ".join(ek_at(k) for k in sorgu.split())}
    puanlar: list[tuple[float, bool, dict]] = []
    for u in urunler:
        if str(u.get("aktif", "evet")).lower() in ("hayir", "hayır", "false", "0"):
            continue
        sonuclar = [_skor(s, a) for s in sorgular for a in _urun_adlari(u)]
        p = max(sk for sk, _ in sonuclar)
        guclu = any(g and sk >= ESIK_KESIN for sk, g in sonuclar)
        if birim and ESIK_ADAY <= p < 100 and urun_birimi(u) == birim:
            p = min(99, p + BIRIM_BONUS)
        puanlar.append((p, guclu, u))
    puanlar.sort(key=lambda x: x[0], reverse=True)
    if not puanlar or puanlar[0][0] < ESIK_ADAY:
        return Eslesme(durum="bulunamadi", adaylar=[u for p, g, u in puanlar[:3] if p >= 40])
    en_iyi, guclu = puanlar[0][0], puanlar[0][1]
    ikinci = puanlar[1][0] if len(puanlar) > 1 else 0
    if guclu and en_iyi >= ESIK_KESIN and en_iyi - ikinci >= ESIK_FARK:
        return Eslesme(durum="kesin", urun=puanlar[0][2], skor=en_iyi)
    if guclu and en_iyi == 100 and ikinci < 100:
        return Eslesme(durum="kesin", urun=puanlar[0][2], skor=en_iyi)
    adaylar = [u for p, g, u in puanlar if p >= max(ESIK_ADAY, en_iyi - 20)][:4]
    return Eslesme(durum="belirsiz", adaylar=adaylar, skor=en_iyi, guclu=guclu)
