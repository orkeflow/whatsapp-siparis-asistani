"""Ürün araması: büyük listede yapay zekaya mesaja yakın ürünler (yazımca ve anlamca) gider.

Gerçek OpenAI'ye gidilmez; sahte gömücü kelimeleri kavramlara çevirip vektör üretir.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.akis import YZ_ADAY_SAYISI, Asistan
from app.depo import SEMA_SURUMU, Depo
from app.katalog import Katalog, ornek_veri_yukle
from app.urun_arama import BOYUT, Gomucu, GommeHatasi, UrunArama

TZ = ZoneInfo("Europe/Istanbul")
BAYI = "905301110004"

# sahte anlam: her kavram bir eksen; kelime o kavramı taşıyorsa eksen 1 olur
KAVRAM = {"yag": 0, "aycicek": 0, "kizartmalik": 0, "sivi": 0,
          "deterjan": 1, "camasir": 1, "temizlik": 1,
          "makarna": 2, "spagetti": 2, "eriste": 2,
          "zeytin": 3, "ezme": 3, "ezmesi": 3}


class SahteGomucu:
    def __init__(self, hata=False):
        self.hata, self.cagrilar = hata, []

    def gom(self, metinler):
        from array import array
        self.cagrilar.append(list(metinler))
        if self.hata:
            raise GommeHatasi("OpenAI 503")
        sonuc = []
        for m in metinler:
            v = [0.0] * BOYUT
            for k in m.split():
                for kok, eksen in KAVRAM.items():
                    if k.startswith(kok):
                        v[eksen] = 1.0
            v[BOYUT - 1] = 0.05  # boş vektör olmasın
            sonuc.append(array("f", v))
        return sonuc


class SahteYZ:
    hazir = True

    def __init__(self):
        self.cagrilar = []
        self.son_olcum = {}

    def yorumla(self, katalog_metni, baglam_metni, metin):
        from app.yapay_zeka import YZHatasi
        self.cagrilar.append(katalog_metni)
        raise YZHatasi("yalnız katalog metnine bakılıyor")


def _urun(kod, ad, birim="koli"):
    return {"kod": kod, "ad": ad, "birim": birim, "fiyat": 10, "stok": 100, "es_anlamlilar": "", "alternatif_kod": "", "aktif": True}


def _depo(urunler):
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    for u in depo.urunler():
        depo.urun_kaydet({**u, "aktif": False})
    for u in urunler:
        depo.urun_kaydet(u)
    return depo


def yaz(asistan, metin, tel=BAYI):
    return "\n".join(c["metin"] for c in asistan.mesaj_isle(tel, metin) if c["tur"] == "bayi_cevap")


def _asistan(depo, yz=None, gomucu=None):
    arama = UrunArama(depo, gomucu)
    k = Katalog(depo)
    arama.guncelle(k.urunler)
    return Asistan(k, depo, simdi=lambda: datetime(2026, 11, 5, 11, 0, tzinfo=TZ), yz=yz, arama=arama)


KUCUK = [_urun("YAG5", "Ayçiçek Yağı 5 L"), _urun("DET10", "Deterjan Toz 10 kg"), _urun("MAK500", "Makarna 500 g")]


def _buyuk():
    liste = [_urun(f"U{i:04d}", f"Kalem {i:04d} Genel Mal") for i in range(1, 2001)]
    liste[1499] = _urun("U1500", "Zeytin Ezmesi 1 kg")
    return liste


# ------------------------------------------------------------ yapay zekaya giden liste
def test_kucuk_listede_butun_liste_gider():
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    yz = SahteYZ()
    a = _asistan(depo, yz=yz)
    a.mesaj_isle(BAYI, "5 koli ayçiçek yağı")
    aktif = [u for u in depo.urunler() if u["aktif"]]
    metin = yz.cagrilar[0]
    assert metin.startswith("ÜRÜN LİSTESİ (ad | birim):\n")
    assert len(metin.splitlines()) == len(aktif) + 1


def test_buyuk_listede_400_otesindeki_urun_de_bulunur():
    yz = SahteYZ()
    a = _asistan(_depo(_buyuk()), yz=yz)
    a.mesaj_isle(BAYI, "3 koli zeytin ezmesi")
    metin = yz.cagrilar[0]
    assert "bu mesaja en yakın ürünler" in metin
    assert "Zeytin Ezmesi 1 kg | koli" in metin.splitlines()[1:6]
    assert len(metin.splitlines()) - 1 <= YZ_ADAY_SAYISI


def test_buyuk_listede_anlamca_yakin_urun_listeye_girer():
    liste = _buyuk()
    liste[1700] = _urun("U1701", "Ayçiçek Yağı 5 L")
    yz = SahteYZ()
    a = _asistan(_depo(liste), yz=yz, gomucu=SahteGomucu())
    a.mesaj_isle(BAYI, "2 koli kızartmalık")
    assert "Ayçiçek Yağı 5 L | koli" in yz.cagrilar[0]


def test_gomme_hatasinda_yazim_aramasi_surer():
    depo = _depo(_buyuk())
    gomucu = SahteGomucu()
    yz = SahteYZ()
    a = _asistan(depo, yz=yz, gomucu=gomucu)
    gomucu.hata = True
    a.mesaj_isle(BAYI, "3 koli zeytin ezmesi")
    assert "Zeytin Ezmesi 1 kg | koli" in yz.cagrilar[0]
    assert any(r["adim"] == "urun_arama" and r["hata"] for r in depo.son_hatalar(10))


# ------------------------------------------------------------ kural yolu
def test_kural_yolu_anlamdan_kendiliginden_oneri_yapmaz():
    # anlam puanı tek başına güvenilir değil: yazımca karşılığı olmayan kalem eskisi gibi çıkarılır
    a = _asistan(_depo(KUCUK), gomucu=SahteGomucu())
    cevap = yaz(a, "2 koli kızartmalık")
    assert "bulunamadı, bu kalemi çıkardım" in cevap


# ------------------------------------------------------------ vektörlerin güncel tutulması
def test_vektorler_yalniz_degisende_yeniden_uretilir():
    depo = _depo(KUCUK)
    g = SahteGomucu()
    arama = UrunArama(depo, g)
    assert arama.guncelle(depo.urunler()) == 3
    assert arama.guncelle(depo.urunler()) == 0
    depo.urun_kaydet({**KUCUK[2], "ad": "Spagetti Makarna 500 g"})
    assert arama.guncelle(depo.urunler()) == 1
    depo.urun_kaydet({**KUCUK[1], "aktif": False})
    arama.guncelle(depo.urunler())
    assert {r["kod"] for r in depo.urun_vektorleri()} == {"YAG5", "MAK500"}


def test_vektorler_firmaya_ozel():
    kok = Depo("sqlite:///:memory:", firma_id=None)
    for f in ("a-gida", "b-gida"):
        kok.firma_ekle(f, f.upper())
    a, b = kok.firma("a-gida"), kok.firma("b-gida")
    a.urun_kaydet(KUCUK[0])
    UrunArama(a, SahteGomucu()).guncelle(a.urunler())
    assert [r["kod"] for r in a.urun_vektorleri()] == ["YAG5"]
    assert b.urun_vektorleri() == []
    assert "urun_vektorleri" not in kok.firma_disa_aktar("a-gida")["tablolar"]


def test_sema_surumu_en_az_7():
    depo = Depo("sqlite:///:memory:")
    assert SEMA_SURUMU >= 7
    assert depo._calistir("SELECT MAX(surum) AS s FROM sema_surumu", getir="bir")["s"] == SEMA_SURUMU


# ------------------------------------------------------------ OpenAI istemcisi
class SahteIstemci:
    def __init__(self, cevaplar):
        self.cevaplar, self.govdeler = list(cevaplar), []

    def post(self, url, json, headers):
        self.govdeler.append(json)
        durum, veri = self.cevaplar.pop(0)
        return httpx.Response(durum, json=veri, request=httpx.Request("POST", url))


def test_gomucu_sirayi_korur_ve_gecici_hatada_tekrar_dener():
    veri = {"data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]}
    ist = SahteIstemci([(429, {}), (200, veri)])
    v = Gomucu("anahtar", istemci=ist, uyku=lambda s: None).gom(["a", "b"])
    assert list(v[0]) == [1.0, 0.0] and list(v[1]) == [0.0, 1.0]
    assert ist.govdeler[0]["dimensions"] == BOYUT and len(ist.govdeler) == 2


def test_gomucu_kalici_hatada_vazgecer():
    ist = SahteIstemci([(401, {"error": "anahtar"})])
    with pytest.raises(GommeHatasi):
        Gomucu("anahtar", istemci=ist, uyku=lambda s: None).gom(["a"])
