"""Geçmiş siparişe atıf ("geçen seferki yağdan"), fiyat talebi ve yapay zeka katmanı."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.akis import Asistan
from app.depo import Depo
from app.katalog import Katalog, ornek_veri_yukle
from app.yapay_zeka import Kalem, Yorum, YZHatasi

TZ = ZoneInfo("Europe/Istanbul")
BAYI = "905301110004"
BASKA_BAYI = "905301110001"
MESAJ = "Mehmet abi, geçen seferki yağdan 10 koli, bir de 5 çuval un gönder. Fiyatı da geçen seferki gibi yap."


class Saat:
    def __init__(self, an):
        self.an = an

    def __call__(self):
        return self.an


class SahteYZ:
    """Ağa çıkmadan yapay zeka cevabı verir. cevaplar: metin -> Yorum (ya da Exception)."""
    hazir = True

    def __init__(self, cevaplar=None):
        self.cevaplar = cevaplar or {}
        self.cagrilar = []
        self.son_olcum = {}

    def yorumla(self, katalog_metni, baglam_metni, metin):
        self.cagrilar.append((katalog_metni, baglam_metni, metin))
        c = self.cevaplar.get(metin)
        if isinstance(c, Exception):
            raise c
        if c is None:
            raise YZHatasi("tanımsız mesaj")
        return c


def yorum(**alan):
    v = {"niyet": "siparis", "kalemler": [], "tum_siparisi_tekrarla": False, "fiyat_talebi": False,
         "secim_veya_miktar": None, "miktar_duzeltme": None, "cevap": ""}
    v.update(alan)
    v["kalemler"] = [Kalem(**{"satir": "", "miktar": None, "birim": None, "gecmise_atif": False, **k}) for k in v["kalemler"]]
    return Yorum(**v)


@pytest.fixture
def ortam():
    depo = Depo("sqlite:///:memory:")
    ornek_veri_yukle(depo)
    katalog = Katalog(depo)
    saat = Saat(datetime(2026, 11, 5, 11, 0, tzinfo=TZ))
    return Asistan(katalog, depo, simdi=saat), depo, katalog, saat


def yaz(asistan, metin, tel=BAYI):
    return [c["metin"] for c in asistan.mesaj_isle(tel, metin) if c["tur"] == "bayi_cevap"]


def siparis_ver(asistan, metin, tel=BAYI):
    yaz(asistan, metin, tel)
    return yaz(asistan, "ONAY", tel)


def ertesi_gun(saat):
    saat.an = datetime(2026, 11, 6, 11, 0, tzinfo=TZ)


# ------------------------------------------------------------ kural yolu
def test_gecen_seferki_yag_gecmisten_bulunur(ortam):
    a, depo, _, saat = ortam
    siparis_ver(a, "10 koli ayçiçek yağı 5 lt, 5 çuval un 50 kg")
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, MESAJ))
    assert "Ayçiçek Yağı 5 L: 10 koli" in cevap
    assert "geçen siparişinizden: SP-261105-001" in cevap
    assert "Un 50 kg: 5 çuval" in cevap
    assert "Makarna" not in cevap and "Küp Şeker" not in cevap
    assert "Fiyat talebinizi" in cevap


def test_gecmiste_iki_yag_varsa_yalniz_onlar_sorulur(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "4 koli ayçiçek yağı 5 lt, 4 koli ayçiçek yağı 1 lt")
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, "geçen seferki yağdan 10 koli"))
    assert "Ayçiçek Yağı 5 L" in cevap and "Ayçiçek Yağı 1 L" in cevap
    assert "Mısırözü" not in cevap and "Zeytinyağı" not in cevap
    cevap = "\n".join(yaz(a, "2"))
    assert "Ayçiçek Yağı 1 L: 10 koli" in cevap


def test_en_son_siparisteki_urun_secilir(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "3 koli ayçiçek yağı 1 lt")
    ertesi_gun(saat)
    siparis_ver(a, "4 koli ayçiçek yağı 5 lt")
    cevap = "\n".join(yaz(a, "geçen seferki yağdan 2 koli"))
    assert "Ayçiçek Yağı 5 L: 2 koli" in cevap


def test_gecmis_yoksa_soylenir_ve_alakasiz_urun_onerilmez(ortam):
    a, *_ = ortam
    cevap = "\n".join(yaz(a, "geçen seferki yağdan 10 koli"))
    assert "geçmiş siparişlerinizde" in cevap
    assert "Makarna" not in cevap and "Küp Şeker" not in cevap
    assert "Yağı" in cevap or "Zeytinyağı" in cevap


def test_iptal_edilen_siparis_gecmis_sayilmaz(ortam):
    a, depo, _, saat = ortam
    siparis_ver(a, "3 koli ayçiçek yağı 1 lt")
    depo.siparis_durum_degistir("SP-261105-001", "iptal")
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, "geçen seferki yağdan 2 koli"))
    assert "geçmiş siparişlerinizde" in cevap
    assert "geçen siparişinizden" not in cevap


def test_baska_bayinin_gecmisi_karismaz(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "3 koli ayçiçek yağı 1 lt", tel=BASKA_BAYI)
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, "geçen seferki yağdan 2 koli"))
    assert "geçmiş siparişlerinizde" in cevap
    assert "geçen siparişinizden" not in cevap


def test_miktarsiz_atifta_miktar_sorulur(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "3 koli ayçiçek yağı 5 lt")
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, "geçen seferki yağdan gönder"))
    assert "Ayçiçek Yağı 5 L" in cevap
    assert "Toplam" not in cevap  # özet değil, miktar sorusu
    cevap = "\n".join(yaz(a, "6 koli"))
    assert "Ayçiçek Yağı 5 L: 6 koli" in cevap
    assert "geçen siparişinizden: SP-261105-001" in cevap


def test_fiyat_degistiyse_ozette_not_ve_toptanciya_bildirim(ortam):
    a, depo, katalog, saat = ortam
    siparis_ver(a, "10 koli ayçiçek yağı 5 lt")
    urun = dict(katalog.urun("YAG-AY5")); urun["fiyat"] = 1200
    depo.urun_kaydet(urun); katalog.yenile()
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, "geçen seferki yağdan 10 koli, fiyatı da geçen seferki gibi olsun"))
    assert "1.140" in cevap and "1.200" in cevap
    assert "x 1.200 =" in cevap  # asistan fiyatı kendi değiştirmez
    hepsi = a.mesaj_isle(BAYI, "ONAY")
    bildirim = next(c["metin"] for c in hepsi if c["tur"] == "yeni_siparis")
    assert "geçen siparişteki fiyat" in bildirim


def test_belirsiz_kalemde_gecen_sefer_alinan_ustte(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "3 koli ayçiçek yağı 1 lt")
    ertesi_gun(saat)
    cevap = "\n".join(yaz(a, "2 koli ayçiçek yağı"))
    assert "1) Ayçiçek Yağı 1 L (koli) (geçen sefer aldınız)" in cevap


def test_miktar_sorusuna_birimli_cevap(ortam):
    a, *_ = ortam
    assert "kaç" in "\n".join(yaz(a, "koli spagetti")).lower()  # birim var miktar yok -> miktar sorusu
    cevap = "\n".join(yaz(a, "4 koli"))
    assert "4 koli" in cevap and "Toplam" in cevap


# ----------------------------------------------------------- yapay zeka yolu
def yz_ortam(ortam, cevaplar):
    a, depo, katalog, saat = ortam
    yz = SahteYZ(cevaplar)
    return Asistan(katalog, depo, simdi=saat, yz=yz), yz


def test_yz_mesaji_anlar_ve_gecmisten_cozer(ortam):
    a, depo, katalog, saat = ortam
    siparis_ver(a, "10 koli ayçiçek yağı 5 lt, 5 çuval un 50 kg")
    ertesi_gun(saat)
    b, yz = yz_ortam(ortam, {MESAJ: yorum(kalemler=[
        {"satir": "geçen seferki yağdan 10 koli", "aranan": "yağ", "miktar": 10, "birim": "koli", "gecmise_atif": True},
        {"satir": "5 çuval un", "aranan": "un", "miktar": 5, "birim": "çuval"}], fiyat_talebi=True)})
    cevap = "\n".join(yaz(b, MESAJ))
    assert "Ayçiçek Yağı 5 L: 10 koli" in cevap and "Un 50 kg: 5 çuval" in cevap
    assert "geçen siparişinizden" in cevap and "Fiyat talebinizi" in cevap
    katalog_metni, baglam, _ = yz.cagrilar[0]
    assert "Ayçiçek Yağı 5 L" in katalog_metni
    assert "SP-261105-001" in baglam  # bayinin geçmişi bağlamda


def test_yz_hata_verirse_kural_yolu_calisir(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "10 koli ayçiçek yağı 5 lt")
    ertesi_gun(saat)
    b, _ = yz_ortam(ortam, {MESAJ: YZHatasi("zaman aşımı")})
    cevap = "\n".join(yaz(b, MESAJ))
    assert "Ayçiçek Yağı 5 L: 10 koli" in cevap


def test_yz_sohbet_cevabi_gider_rakamli_cevap_gitmez(ortam):
    b, _ = yz_ortam(ortam, {
        "günaydın nasılsınız": yorum(niyet="sohbet", cevap="Günaydın, iyiyiz teşekkürler. Siparişinizi yazabilirsiniz."),
        "yarın gelir mi": yorum(niyet="diger", cevap="Evet, yarın 10'da gelir."),
    })
    assert yaz(b, "günaydın nasılsınız") == ["Günaydın, iyiyiz teşekkürler. Siparişinizi yazabilirsiniz."]
    cevap = yaz(b, "yarın gelir mi")[0]
    assert "10" not in cevap  # yapay zekanın rakamlı (söz veren) cevabı gönderilmez


def test_yz_onay_niyeti_siparis_acmaz(ortam):
    b, _ = yz_ortam(ortam, {
        "5 koli spagetti": yorum(kalemler=[{"aranan": "spagetti", "miktar": 5, "birim": "koli"}]),
        "tamamdır abi gönderin": yorum(niyet="onay"),
    })
    yaz(b, "5 koli spagetti")
    cevap = yaz(b, "tamamdır abi gönderin")[0]
    assert "Onayla" in cevap and "Spagetti" in cevap
    assert "Sipariş numaranız" not in cevap


def test_yz_siparis_durumu_kayittan_gelir(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "10 koli spagetti")
    b, _ = yz_ortam(ortam, {"siparişim ne durumda": yorum(niyet="siparis_durumu", cevap="Yolda, 2 saate gelir.")})
    cevap = yaz(b, "siparişim ne durumda")[0]
    assert "SP-261105-001" in cevap and "Kontrol bekliyor" in cevap
    assert "2 saate" not in cevap


def test_yz_soru_bekleyen_yazili_secim(ortam):
    a, _, _, saat = ortam
    siparis_ver(a, "4 koli ayçiçek yağı 5 lt, 4 koli ayçiçek yağı 1 lt")
    ertesi_gun(saat)
    b, _ = yz_ortam(ortam, {
        "geçen seferki yağdan 10 koli": yorum(kalemler=[{"aranan": "yağ", "miktar": 10, "birim": "koli", "gecmise_atif": True}]),
        "5 litrelik olan": yorum(niyet="soru_cevabi", secim_veya_miktar=None),
    })
    soru = "\n".join(yaz(b, "geçen seferki yağdan 10 koli"))
    no = "1" if "1) Ayçiçek Yağı 5 L" in soru else "2"
    b.yz.cevaplar["5 litrelik olan"] = yorum(niyet="soru_cevabi", secim_veya_miktar=float(no))
    cevap = "\n".join(yaz(b, "5 litrelik olan"))
    assert "Ayçiçek Yağı 5 L: 10 koli" in cevap
