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
    m = re.sub(r"(?<=\d),(?=\d)", ".", m)  # 2,5 -> 2.5
    m = re.sub(r"[^a-z0-9.\s]", " ", m)
    m = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", m)
    return re.sub(r"\s+", " ", m).strip()


# --- Birimler ---------------------------------------------------------------

BIRIM_ESLERI: dict[str, str] = {
    "koli": "koli", "kl": "koli", "kol": "koli", "kli": "koli", "koliy": "koli", "koliye": "koli",
    "adet": "adet", "ad": "adet", "adt": "adet", "ade": "adet", "tane": "adet", "tn": "adet", "tne": "adet",
    "kg": "kg", "kilo": "kg", "kilogram": "kg", "kgr": "kg", "kilogr": "kg",
    "kasa": "kasa", "ks": "kasa", "kasaa": "kasa",
    "paket": "paket", "pk": "paket", "pkt": "paket", "pak": "paket",
    "cuval": "cuval", "cvl": "cuval",
    "teneke": "teneke", "tnk": "teneke",
    "bidon": "bidon", "bdn": "bidon",
}

SAYI_KELIMELERI = {
    "yarim": 0.5, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7,
    "sekiz": 8, "dokuz": 9, "on": 10, "onbes": 15, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50,
    "yuz": 100,
}

_SAYI = r"(\d+(?:\.\d+)?)"

# Sipariş dışı kelimeler: ürün adı sanılmasın diye satırdan atılır.
DOLGU_KELIMELERI = {
    "urunu", "urun", "tane", "lazim", "istiyorum", "isterim", "gonder", "gonderin", "gonderir", "misiniz", "musunuz",
    "yolla", "yollar", "rica", "ederim", "lutfen", "da", "de", "ayrica", "bir", "birde", "siparis", "siparisim",
    "siparisimiz", "asagidaki", "gibi", "merhaba", "merhabalar", "selam", "selamlar", "slm", "mrb", "iyi", "gunler",
    "calismalar", "kolay", "gelsin", "tesekkurler", "tesekkur", "sagol", "sagolun", "abi", "abla", "hocam", "usta",
    "bey", "hanim", "hayirli", "isler", "bugun", "yarin", "icin", "olsun", "acil", "bize", "bana", "ile",
    "tamam", "evet", "ok", "okey", "olur", "peki", "tmm",
}


def birim_bul(kelime: str) -> str | None:
    if kelime in BIRIM_ESLERI:
        return BIRIM_ESLERI[kelime]
    # "kolı", "koil" gibi yazım hataları (en az 4 harf)
    if len(kelime) >= 4:
        for aday in ("koli", "adet", "kasa", "paket", "kilo", "cuval", "teneke", "bidon"):
            if fuzz.ratio(kelime, aday) >= 75:
                return BIRIM_ESLERI.get(aday, aday)
    return None


# --- Satır ayrıştırma -------------------------------------------------------

@dataclass
class Satir:
    ham: str
    miktar: float | None = None
    birim: str | None = None
    urun_metni: str = ""


# Ambalaj birimleri: aynı satırda bunlardan birden fazla geçiyorsa satırda birden çok kalem vardır.
# (kg, l, g gibi ölçüler ürün adının parçası da olabildiği için bölme sebebi sayılmaz.)
_AMBALAJ = r"(?:koli|kl|kasa|ks|[cç]uval|[cç]vl|paket|pkt|pk|adet|ad|tane|teneke|bidon)"
_CIFT = re.compile(r"\d+(?:[.,]\d+)?\s*" + _AMBALAJ + r"\b", re.IGNORECASE)


def _coklu_kalemi_bol(parca: str) -> list[str]:
    ciftler = list(_CIFT.finditer(parca))
    if len(ciftler) < 2:
        return [parca]
    if parca[ciftler[-1].end():].strip(" .,!"):          # "5 koli X 3 koli Y": miktar önde
        kesimler = [c.start() for c in ciftler[1:]]
    else:                                                  # "X 5 koli Y 3 koli": miktar sonda
        kesimler = [c.end() for c in ciftler[:-1]]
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
            q = q.strip(" -•*.\t")
            if q:
                sonuc.append(q)
    return sonuc


def satiri_coz(ham: str) -> Satir:
    """'5 koli ayçiçek yağı' -> miktar=5, birim=koli, urun_metni='aycicek yagi'."""
    s = Satir(ham=ham)
    m = normalize(ham)
    # 5koli -> 5 koli, x5 -> 5
    m = re.sub(r"(\d)([a-z])", r"\1 \2", m)
    m = re.sub(r"\bx\s*(\d)", r"\1", m)
    m = re.sub(r"(\d)\s*x\b", r"\1", m)
    kelimeler = m.split()
    # sayı kelimelerini rakama çevir ("iki koli")
    kelimeler = [str(SAYI_KELIMELERI[k]) if k in SAYI_KELIMELERI else k for k in kelimeler]

    kullanilan: set[int] = set()
    # 1) sayı + birim çifti (her yerde)
    for i in range(len(kelimeler) - 1):
        if re.fullmatch(_SAYI, kelimeler[i]):
            b = birim_bul(kelimeler[i + 1])
            if b:
                s.miktar, s.birim = float(kelimeler[i]), b
                kullanilan |= {i, i + 1}
                break
    # 2) birim yok: başta ya da sonda yalnız sayı
    if s.miktar is None and kelimeler:
        if re.fullmatch(_SAYI, kelimeler[0]) and len(kelimeler) > 1:
            s.miktar = float(kelimeler[0]); kullanilan.add(0)
        elif re.fullmatch(_SAYI, kelimeler[-1]) and len(kelimeler) > 1:
            s.miktar = float(kelimeler[-1]); kullanilan.add(len(kelimeler) - 1)
    # 3) sayı yok ama birim var ("koli domates")
    if s.birim is None:
        for i, k in enumerate(kelimeler):
            if i not in kullanilan and k in BIRIM_ESLERI and len(kelimeler) > 1:
                s.birim = BIRIM_ESLERI[k]; kullanilan.add(i)
                break
    dolgu = DOLGU_KELIMELERI
    s.urun_metni = " ".join(k for i, k in enumerate(kelimeler) if i not in kullanilan and k not in dolgu).strip()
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


def _urun_adlari(urun: dict) -> list[str]:
    adlar = [urun.get("ad", ""), urun.get("kod", "")]
    adlar += [e for e in str(urun.get("es_anlamlilar", "")).split(",")]
    return [normalize(a) for a in adlar if a and a.strip()]


_KELIME_ESLERI = {"lt": "l", "litre": "l", "ltr": "l", "gr": "g", "gram": "g", "kilo": "kg", "kgr": "kg"}


def _sadelestir(metin: str) -> str:
    metin = re.sub(r"(\d)([a-z])", r"\1 \2", metin)
    return " ".join(_KELIME_ESLERI.get(k, k) for k in metin.split())


def _skor(sorgu: str, ad: str) -> float:
    sorgu, ad = _sadelestir(sorgu), _sadelestir(ad)
    if not sorgu or not ad:
        return 0
    # sorguda ve adda sayı varsa ama hiçbiri tutmuyorsa (1 L / 5 L) büyük ceza
    s_sayi = {k for k in sorgu.split() if re.fullmatch(_SAYI, k)}
    a_sayi = {k for k in ad.split() if re.fullmatch(_SAYI, k)}
    ceza = 30 if (s_sayi and a_sayi and not (s_sayi & a_sayi)) else 0
    return max(0, _ham_skor(sorgu, ad) - ceza)


def _ham_skor(sorgu: str, ad: str) -> float:
    if sorgu == ad:
        return 100
    # kısaltma: sorgudaki her kelime adda bir kelimenin başı mı? ("ayc yag" ~ "aycicek yagi")
    sk, ak = sorgu.split(), ad.split()
    onek = all(any(a.startswith(k) for a in ak) for k in sk if not k.replace(".", "").isdigit())
    sayilar_uyumlu = all(k in ak or any(k in a for a in ak) for k in sk if k.replace(".", "").isdigit())
    onek_skor = 92 if (onek and sayilar_uyumlu and len(sorgu) >= 3) else 0
    return max(
        onek_skor,
        fuzz.token_sort_ratio(sorgu, ad),
        fuzz.token_set_ratio(sorgu, ad) * 0.95,
        fuzz.ratio(sorgu, ad),
    )


BIRIM_BONUS = 5      # yazılan birim ürünün satış birimiyle aynıysa


def urun_birimi(urun: dict) -> str:
    b = normalize(str(urun.get("birim", "")))
    return BIRIM_ESLERI.get(b, b)


def urun_eslestir(urun_metni: str, urunler: list[dict], birim: str | None = None) -> Eslesme:
    sorgu = normalize(urun_metni)
    if not sorgu:
        return Eslesme(durum="bulunamadi")
    puanlar: list[tuple[float, dict]] = []
    for u in urunler:
        if str(u.get("aktif", "evet")).lower() in ("hayir", "hayır", "false", "0"):
            continue
        p = max(_skor(sorgu, a) for a in _urun_adlari(u))
        if birim and ESIK_ADAY <= p < 100 and urun_birimi(u) == birim:
            p = min(99, p + BIRIM_BONUS)
        puanlar.append((p, u))
    puanlar.sort(key=lambda x: x[0], reverse=True)
    if not puanlar or puanlar[0][0] < ESIK_ADAY:
        return Eslesme(durum="bulunamadi", adaylar=[u for p, u in puanlar[:3] if p >= 40])
    en_iyi, ikinci = puanlar[0][0], (puanlar[1][0] if len(puanlar) > 1 else 0)
    if en_iyi >= ESIK_KESIN and en_iyi - ikinci >= ESIK_FARK:
        return Eslesme(durum="kesin", urun=puanlar[0][1], skor=en_iyi)
    if en_iyi == 100 and ikinci < 100:
        return Eslesme(durum="kesin", urun=puanlar[0][1], skor=en_iyi)
    adaylar = [u for p, u in puanlar if p >= max(ESIK_ADAY, en_iyi - 20)][:4]
    return Eslesme(durum="belirsiz", adaylar=adaylar, skor=en_iyi)
