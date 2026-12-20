"""Sepet düzenleme ve sohbet komutları (kural yolu; yapay zeka kapalıyken de çalışır).

"yağı çıkar", "son ürünü çıkar", "yağı 5 koli yap", "10 değil 100", "bundan 2 tane daha", "hepsini iptal et",
"siparişimi göster", "şimdilik beklet", "spagetti kaç para", "merhaba kolay gelsin" gibi mesajları tanır.
Yalnız komutu çözer; sepete uygulamak, ürün bulmak ve fiyat yazmak akis.Asistan'ın işidir.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .eslestirme import BIRIM_ESLERI, DOLGU_KELIMELERI, birim_bul, normalize

_SAYI = r"\d+(?:\.\d+)?"


@dataclass
class Komut:
    tur: str                       # selam | ucretsiz | sepet_goster | beklet | tumunu_iptal | kalem_cikar |
    #                                miktar_ayarla | kaleme_ekle | fiyat_sor
    hedef: str = ""                # ürün tarifi; "son" = son eklenen kalem
    miktar: float | None = None    # yeni miktar (miktar_ayarla) ya da eklenecek miktar (kaleme_ekle)
    birim: str | None = None
    eski_miktar: float | None = None   # "10 değil 100": sepetteki 10'luk kalem
    kalan: str = ""                # "yağı çıkar yerine 3 koli süt ekle": çıkardıktan sonra işlenecek sipariş metni


SELAM_KELIMELERI = {
    "merhaba", "merhabalar", "selam", "selamlar", "slm", "mrb", "mrhb", "sa", "selamun", "aleykum", "aleykumselam",
    "gunaydin", "iyi", "gunler", "aksamlar", "sabahlar", "kolay", "gelsin", "nasilsiniz", "nasilsin", "naber",
    "hayirli", "isler", "tesekkurler", "tesekkur", "ederim", "sagol", "sagolun", "abi", "abla", "hocam", "usta",
    "kardesim", "bey", "hanim", "efendim", "hayirlisi", "calismalar", "kolaylikla", "bol", "kazanclar",
}
_OLUMSUZ = re.compile(r"\b(?:etme|etmeyin|etmeyiniz|degil)\b")
_CIKAR_FIILI = re.compile(
    r"\b(?:cikar\w*|cikart\w*|sil|silin|silelim|kaldir\w*|iptal|vazgec\w*|istemiyorum|istemiyoruz|olmasin"
    r"|gerek\s+yok|lazim\s+degil|almiyorum|almayacagim)\b")
_TUMU = {"hepsi", "hepsini", "tumu", "tumunu", "tamami", "tamamini", "siparis", "siparisi", "siparisim", "siparisimi",
         "siparisimizi", "sepet", "sepeti", "sepetimi", "her", "sey", "hersey", "herseyi", "seyi", "butun", "komple",
         "tamamen", "bunlari", "hepsinden"}
_SON = {"son", "sonuncu", "sonuncuyu", "sonuncusunu", "en", "urun", "urunu", "kalem", "kalemi", "eklenen", "ekledigim",
        "ekledigimi", "yazdigim", "yazdigimi", "sonu"}
_ZAMIR = {"bundan", "ondan", "sundan", "bunu", "onu", "sunu", "bu", "o", "su", "bunlardan", "aynisindan", "aynisi",
          "ayni", "urunden"}
_YUKLEM = {"et", "edin", "ediyorum", "ettim", "edelim", "ediniz", "eder", "misin", "misiniz", "musun", "lutfen",
           "artik", "simdilik", "tamamen", "yap", "yapin", "yapar", "yapalim", "olsun", "olacak", "olacakti", "yaz",
           "yazin", "ekle", "ekleyin", "ekler", "koy", "koyun", "daha", "lazim", "istiyorum", "dan", "den", "yi", "yu",
           "i", "u", "da", "de", "ben", "biz", "pardon", "ozur", "dilerim", "yanlis", "yazdim", "yazmisim", "yazmistim",
           "demistim", "dedim", "istemistim", "yerine", "kadar"}
_FIYAT = re.compile(r"\b(?:fiyat\w*|kac\s+para|kaca|ne\s+kadar|kac\s+tl|kac\s+lira|ucret\w*|tutar\w*)\b")
_FIYAT_DOLGU = {"nedir", "ne", "kadar", "acaba", "listesi", "liste", "guncel", "bugun", "bugunku", "nasil", "kac",
                "para", "tl", "lira", "tutar", "tutari", "tutuyor", "olur", "olacak", "var", "mi", "mu", "verir",
                "misiniz", "musunuz", "ogrenebilir", "ogrenmek", "soyler", "soyleyin", "yazar", "bilgi", "fiyatlar",
                "fiyatlari", "fiyati", "fiyat", "fiyatini", "fiyatiniz", "fiyatlariniz", "kaca", "ucret", "ucreti",
                "urunlerin", "urunler", "hepsinin", "tum", "tumunun", "sizin", "sizde", "simdi", "su", "an", "suan"}


def _sayi(x: str) -> float:
    return float(x)


def _temiz(kelimeler, *atilacak) -> str:
    """Ürün tarifinde kalacak kelimeler: dolgu, sayı ve birim atılır."""
    yasak = set().union(*atilacak) | DOLGU_KELIMELERI
    return " ".join(k for k in kelimeler if k not in yasak and not re.fullmatch(_SAYI, k) and not birim_bul(k)).strip()


def _birim(kelimeler) -> str | None:
    for k in kelimeler:
        b = BIRIM_ESLERI.get(k)
        if b:
            return b
    return None


def coz(metin: str) -> Komut | None:
    n = normalize(metin)
    if not n:
        return None
    k = n.split()
    kume = set(k)
    rakam = bool(re.search(r"\d", n))

    if kume & {"ucretsiz", "bedava", "beles", "bedavaya", "parasiz"}:
        return Komut("ucretsiz")
    if not rakam and kume <= SELAM_KELIMELERI:
        return Komut("selam")

    if (re.search(r"\b(?:siparis\w*|sepet\w*)\s+(?:goster\w*|gor\w*|listele\w*|oku\w*|nedir|ne)\b", n)
            or re.search(r"\b(?:sepet\w*|siparis\w*)(?:de|te)?\s+ne(?:ler)?\s+var\b", n)
            or re.search(r"\bne(?:ler)?\s+(?:yazdim|yazmistim|siparis\s+ettim|ekledim)\b", n)
            or n in ("sepet", "sepetim", "sepetimi", "siparisim", "sepeti goster")):
        return Komut("sepet_goster")

    if not rakam and re.search(r"\b(?:beklet\w*|bekle|beklesin|sonra\s+devam|sonra\s+tamamla\w*|sonra\s+bakar\w*"
                               r"|sonra\s+onayla\w*)\b", n):
        return Komut("beklet")

    # "10 değil 100", "yanlış yazdım 10 değil 100 olacak"
    m = re.search(r"(" + _SAYI + r")\s*(?:\w+\s+)?degil\s+(?:de\s+)?(" + _SAYI + r")", n)
    if m:
        return Komut("miktar_ayarla", hedef=_temiz(k, _YUKLEM, _ZAMIR, {"degil"}), miktar=_sayi(m.group(2)),
                     birim=_birim(k), eski_miktar=_sayi(m.group(1)))
    # "5 koli yağ yazmıştım 3 olsun"
    m = re.search(r"(" + _SAYI + r")\s+(.*?)\b(?:yazmistim|yazdim|yazmisim|demistim|dedim|istemistim)\b\s*(.*?)(" + _SAYI
                  + r")\b", n)
    if m:
        return Komut("miktar_ayarla", hedef=_temiz(m.group(2).split(), _YUKLEM, _ZAMIR), miktar=_sayi(m.group(4)),
                     birim=_birim(k), eski_miktar=_sayi(m.group(1)))

    # çıkarma / iptal ("şekerden vazgeçtim", "son ürünü çıkar", "hepsini iptal et", "yağı çıkar yerine 3 koli süt ekle")
    on, kalan = (n.split(" yerine ", 1) + [""])[:2] if " yerine " in n else (n, "")
    artir = re.search(_SAYI + r"\s*(?:\w+\s+)?(?:a|e|ya|ye)?\s*cikar", on)   # "spagettiyi 10 a çıkar": miktar
    if _CIKAR_FIILI.search(on) and not artir and not (_OLUMSUZ.search(on) and "iptal" in on):
        govde = _CIKAR_FIILI.sub(" ", on).split()
        if rakam and not kalan and re.search(_SAYI + r"\s+\w+\s+(?:\w+\s+)?(?:daha)\b", on):
            pass   # "2 koli daha ekle" bir çıkarma değil
        else:
            hedef = _temiz(govde, _YUKLEM, _ZAMIR)
            kelimeler = set(hedef.split())
            if not hedef or kelimeler <= _TUMU:
                return None if kalan else Komut("tumunu_iptal")
            if kelimeler <= _SON:
                return Komut("kalem_cikar", hedef="son", kalan=kalan)
            return Komut("kalem_cikar", hedef=hedef, kalan=kalan)

    # "bundan 2 tane daha ekle", "yağdan 2 koli daha", "2 tane daha"
    m = re.search(r"(" + _SAYI + r")\s+(?:\w+\s+){0,2}daha\b", n)
    if m:
        hedef = _temiz(k, _YUKLEM, _ZAMIR)
        zamir = bool(kume & _ZAMIR) or not hedef
        birim = None if "tane" in kume else _birim(k)   # "2 tane daha": kalemin kendi biriminden
        return Komut("kaleme_ekle", hedef="son" if zamir else hedef, miktar=_sayi(m.group(1)), birim=birim)

    # "yağı 5 koli yap", "spagettiyi 10 a çıkar": hedef sayıdan önce yazılır (sepette yoksa normal sipariş sayılır)
    m = re.match(r"(.+?)\s+(" + _SAYI + r")\s*(\w+)?\s*(?:a|e|ya|ye)?\s*(?:yap\w*|olsun|olacak|olarak\s+degistir\w*"
                 r"|cikar\w*|dusur\w*|indir\w*|guncelle\w*)\b", n)
    if m and not re.search(r"\d", m.group(1)):
        hedef = _temiz(m.group(1).split(), _YUKLEM, _ZAMIR)
        if hedef:
            return Komut("miktar_ayarla", hedef=hedef, miktar=_sayi(m.group(2)), birim=_birim(k))

    if _FIYAT.search(n) and not re.search(r"\b(?:gecen|eski|onceki|ayni)\b|\bindirim", n):
        return Komut("fiyat_sor", hedef=_temiz(k, _FIYAT_DOLGU))
    return None
