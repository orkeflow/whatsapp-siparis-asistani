"""Deneme/abonelik bitişi haberleri (2026-12-07).

Eskiden süre bitince bayinin mesajı sessizce düşüyordu (abonelik_pasif), firmaya da Orkeflow'a da haber gitmiyordu.
Şimdi: bitime 3 günden az kalınca ve bitince firma sahibine (rapor numarası) ve Orkeflow'a birer kez haber gider;
süresi bitmiş firmaya yazan bayi günde bir kez "hat kapalı" cevabı alır.
"""
from datetime import timedelta

from tests.test_telegram import BAYI, RAPOR, _bagla, _kisi, _metin, sistem  # noqa: F401

PATRON, BAYI_ID = 900, 700


class SahteOrkeflow:
    hazir = True

    def __init__(self):
        self.giden = []

    def gonder(self, metin):
        self.giden.append(metin)


def _hazirla(s):
    _bagla(s)
    for kim, tel in ((PATRON, RAPOR), (BAYI_ID, BAYI)):
        _metin(s, kim, "/start")
        _kisi(s, kim, tel)
    s.ork = SahteOrkeflow()
    s.main.teknisyen.telegram = s.ork
    s.tg.cagrilar.clear()


def _bitis(s, fark):
    an = s.main._tr_simdi() + fark
    s.main.kok_depo.firma_guncelle("gunes", deneme_bitis=an.isoformat(timespec="seconds"))


def _giden(s, sohbet):
    return [g["text"] for g in s.tg.mesajlar() if str(g.get("chat_id")) == str(sohbet)]


def _gunduz(s):
    return s.main._tr_simdi().replace(hour=11, minute=5)


def test_bitime_uc_gunden_az_kalinca_bir_kez_haber(sistem):
    _hazirla(sistem)
    _bitis(sistem, timedelta(days=2, hours=5))
    sistem.main.abonelik_hatirlatma_hepsi(_gunduz(sistem))
    patron = _giden(sistem, PATRON)
    assert len(patron) == 1 and "bitiyor" in patron[0]
    assert len(sistem.ork.giden) == 1 and "Güneş Gıda" in sistem.ork.giden[0]
    sistem.main.abonelik_hatirlatma_hepsi(_gunduz(sistem))   # aynı haber ikinci kez gitmez
    assert len(_giden(sistem, PATRON)) == 1 and len(sistem.ork.giden) == 1


def test_uzak_bitiste_haber_yok(sistem):
    _hazirla(sistem)
    _bitis(sistem, timedelta(days=5))
    sistem.main.abonelik_hatirlatma_hepsi(_gunduz(sistem))
    assert _giden(sistem, PATRON) == [] and sistem.ork.giden == []


def test_bitince_bir_kez_haber(sistem):
    _hazirla(sistem)
    _bitis(sistem, -timedelta(hours=1))
    sistem.main.abonelik_hatirlatma_hepsi(_gunduz(sistem))
    sistem.main.abonelik_hatirlatma_hepsi(_gunduz(sistem))
    patron = _giden(sistem, PATRON)
    assert len(patron) == 1 and "bitti" in patron[0]
    assert len(sistem.ork.giden) == 1 and "bitti" in sistem.ork.giden[0]


def test_gece_haber_gitmez(sistem):
    _hazirla(sistem)
    _bitis(sistem, -timedelta(hours=1))
    sistem.main.abonelik_hatirlatma_hepsi(sistem.main._tr_simdi().replace(hour=23, minute=5))
    assert _giden(sistem, PATRON) == [] and sistem.ork.giden == []


def test_suresiz_ve_test_firmasina_haber_gitmez(sistem):
    _hazirla(sistem)
    sistem.main.kok_depo.firma_guncelle("gunes", plan="suresiz")
    sistem.main.abonelik_hatirlatma_hepsi(_gunduz(sistem))
    assert _giden(sistem, PATRON) == [] and sistem.ork.giden == []


def test_suresi_biten_firmanin_bayisine_gunde_bir_kez_hat_kapali(sistem):
    _hazirla(sistem)
    _bitis(sistem, -timedelta(hours=1))
    _metin(sistem, BAYI_ID, "merhaba")
    _metin(sistem, BAYI_ID, "sipariş vermek istiyorum")
    bayi = _giden(sistem, BAYI_ID)
    assert len(bayi) == 1 and "kapalı" in bayi[0] and "Güneş Gıda" in bayi[0]


def test_aktif_firmada_hat_kapali_denmez(sistem):
    _hazirla(sistem)
    _metin(sistem, BAYI_ID, "merhaba")
    assert not any("kapalı" in t for t in _giden(sistem, BAYI_ID))
