"""Panel rolleri ve izinleri. Tek izin tablosu: ekran menüyü, sunucu her adresi buradan denetler.

Roller kullanicilar.rol sütununda durur. 'firma' eski hesapların rolüdür ve Firma yöneticisi demektir. 'orkeflow'
(Orkeflow yöneticisi) firma panelinden hiçbir şekilde verilemez.
"""
from __future__ import annotations

import json

ROLLER = {
    "firma": "Firma yöneticisi",
    "siparis": "Sipariş personeli",
    "depo": "Depo personeli",
    "izleyici": "Görüntüleme yetkili",
}
ROL_ACIKLAMALARI = {
    "firma": "Panelin tamamını kullanır, personel ekler, ayarları değiştirir.",
    "siparis": "Siparişleri düzeltir, onaylar, reddeder; mesajları gönderir. Ürün ve bayileri yalnız görür.",
    "depo": "Siparişleri hazırlar ve teslim eder, stok günceller. Satış fiyatını görür, değiştiremez.",
    "izleyici": "Yalnız seçtiğiniz bölümleri görür, hiçbir şeyi değiştiremez.",
}
ORKEFLOW_ADI = "Orkeflow yöneticisi"

# ortak: her rol girer (kabuk, kendi hesabı, destek talebi)
_ORTAK = {"panel", "destek"}
_HEPSI = _ORTAK | {
    "genel", "siparis.gor", "siparis.karar", "siparis.ilerlet", "urun.gor", "urun.duzenle", "urun.fiyat",
    "bayi.gor", "bayi.duzenle", "rapor.siparis", "rapor.stok", "rapor.personel", "mesaj", "icmal.gonder",
    "telegram", "personel", "ayarlar",
}
IZINLER = {
    "firma": _HEPSI,
    "siparis": _ORTAK | {"genel", "siparis.gor", "siparis.karar", "siparis.ilerlet", "urun.gor", "bayi.gor", "rapor.siparis", "mesaj"},
    "depo": _ORTAK | {"genel", "siparis.gor", "siparis.ilerlet", "urun.gor", "urun.duzenle", "rapor.stok"},
    "izleyici": _ORTAK | {"genel"},
}
# izleyiciye firma yöneticisinin tek tek açtığı bölümler
BOLUMLER = {
    "siparisler": ("Siparişler", {"siparis.gor"}),
    "urunler": ("Ürünler ve stok", {"urun.gor"}),
    "bayiler": ("Bayiler", {"bayi.gor"}),
    "raporlar": ("Raporlar", {"rapor.siparis", "rapor.stok"}),
}


def bolumleri_oku(ham: str | None) -> list[str]:
    try:
        v = json.loads(ham or "[]")
    except ValueError:
        return []
    return [b for b in BOLUMLER if isinstance(v, list) and b in v]


def izinler(rol: str, ham_bolumler: str | None = None) -> set[str]:
    """Rolün izinleri. Tanınmayan rol yalnız ortak ekranlara girer (hata güvenli tarafta kalır)."""
    if rol == "orkeflow":
        return set(_HEPSI)
    sonuc = set(IZINLER.get(rol, _ORTAK))
    if rol == "izleyici":
        for b in bolumleri_oku(ham_bolumler):
            sonuc |= BOLUMLER[b][1]
    return sonuc


def rol_adi(rol: str) -> str:
    if rol == "bayi":   # panel rolü değildir; bayinin Telegram'dan yaptığı işlem geçmişte böyle görünür
        return "Bayi"
    return ORKEFLOW_ADI if rol == "orkeflow" else ROLLER.get(rol, "Personel")
