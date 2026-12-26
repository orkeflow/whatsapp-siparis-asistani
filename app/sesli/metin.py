"""Telefonda soylenen urun ve bayi adlarini aramaya hazir hale getirir."""
import re

_TR = str.maketrans("çğıöşüâîû", "cgiosuaiu")
_BIRIMLER = [
    (r"\bmililitre\b|\bmili litre\b", "ml"),
    (r"\blitrelik\b|\blitre\b|\blt\b|\blitr\b", "l"),
    (r"\bkilogram\b|\bkiloluk\b|\bkilo\b|\bkg\.?", "kg"),
    (r"\bgramlik\b|\bgram\b|\bgr\b", "g"),
    (r"\bsantilitre\b|\bcl\b", "cl"),
]


_BIRLER = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
_ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70, "seksen": 80,
          "doksan": 90}
_EK = r"(?:lik|luk|li|lu)?"   # beslik, otuzlu, onluk...


def _sayilar(m: str) -> str:
    """Telefonda soylenen sayi kelimelerini rakama cevirir: 'yirmi bes' -> 25, 'bir bucuk' -> 1.5."""
    onlar, birler = "|".join(_ONLAR), "|".join(_BIRLER)
    m = re.sub(rf"\b(?:({onlar}) ?)?({birler})? ?bucuk\b",
               lambda x: str(_ONLAR.get(x[1], 0) + _BIRLER.get(x[2], 0) + 0.5) if (x[1] or x[2]) else x[0], m)
    m = re.sub(r"\byarim\b|\byarimlik\b", "0.5", m)
    m = re.sub(rf"\b(?:(yuz) ?)?(?:({onlar}) ?)?({birler})?{_EK}\b",
               lambda x: str((100 if x[1] else 0) + _ONLAR.get(x[2], 0) + _BIRLER.get(x[3], 0))
               if (x[1] or x[2] or x[3]) else x[0], m)
    return m


def sade(metin: str | None) -> str:
    """Kucuk harf, Turkce harfsiz, sayilar rakamla, birimleri tek bicime indirgenmis, noktalamasiz metin."""
    if not metin:
        return ""
    m = metin.replace("I", "ı").replace("İ", "i").lower().translate(_TR)
    m = re.sub(r"(\d),(\d)", r"\1.\2", m)              # 0,5 -> 0.5
    m = re.sub(r"[^a-z0-9. ]+", " ", m)
    m = _sayilar(m)
    m = re.sub(r"(\d)([a-z])", r"\1 \2", m)           # 5lt -> 5 lt
    m = re.sub(r"\b(\d+) (?:lik|luk|li|lu)\b", r"\1", m)   # 5'lik -> 5
    for kalip, yerine in _BIRIMLER:
        m = re.sub(kalip, yerine, m)
    m = re.sub(r"(?<!\d )(?<!\d)\bl\b", "1 l", m)   # sayisiz 'litrelik' = 1 litre
    return re.sub(r"\s+", " ", m).strip(" .")


def telefon(numara: str | None) -> str | None:
    """Turk numarasini +905xxxxxxxxx bicimine getirir. Tanimazsa None."""
    if not numara:
        return None
    r = re.sub(r"\D", "", numara)
    if r.startswith("0090"):
        r = r[2:]
    if len(r) == 12 and r.startswith("90"):
        return "+" + r
    if len(r) == 11 and r.startswith("0"):
        return "+90" + r[1:]
    if len(r) == 10:
        return "+90" + r
    return None
