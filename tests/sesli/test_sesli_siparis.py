"""Siparis kaydinin veritabanisiz denemesi: sahte baglanti SQL'in anlamini taklit eder (stok kosullu duser).
Guvenlik taramasi 2026-12-17: F-b4b5664c31, X-649bd3c516, X-392061e28a (stok), X-dfb3774798 (soz saklama)."""
import pytest

from app.sesli import siparis


class SahteBag:
    def __init__(self, stok_once, stok_islemde=None):
        """stok_once: on denetimin gordugu stok; stok_islemde: islem icindeki gercek stok (yaristan siparis)."""
        self.stok_once, self.stok = stok_once, stok_islemde if stok_islemde is not None else stok_once
        self.columns, self.adimlar, self.kalemler, self.siparis = None, [], [], None

    def run(self, sql, **p):
        s = " ".join(sql.split())
        self.columns = None
        if s in ("begin", "commit", "rollback"):
            self.adimlar.append(s)
            return []
        if "from bayiler" in s:
            self.columns = [{"name": a} for a in ("id", "kod", "ad", "yetkili", "telefon", "bolge")]
            return [[1, "B001", "Yildiz Market", None, None, None]]
        if s.startswith("select id, kod, ad, birim, fiyat, stok, aktif from urunler"):
            self.columns = [{"name": a} for a in ("id", "kod", "ad", "birim", "fiyat", "stok", "aktif")]
            return [[9, "YAG-1", "Yag 5 L", "koli", 100, self.stok_once, True]] if "yag-1" in p["k"] else []
        if s.startswith("select stok from urunler"):
            return [[self.stok]]
        if s.startswith("update urunler set stok"):
            if "stok >= :m" not in s:              # kosulsuz dusum: eski davranis
                self.stok -= p["m"]
                return [[9]]
            if self.stok is None or self.stok >= p["m"]:
                self.stok = None if self.stok is None else self.stok - p["m"]
                return [[9]]
            return []
        if s.startswith("insert into siparisler"):
            self.siparis = p
            return [[10]]
        if s.startswith("insert into siparis_kalemleri"):
            self.kalemler.append(p)
            return []
        if "count(*)" in s:
            return [[0]]
        return []


def _kaydet(c, kalemler, **k):
    return siparis.kaydet(c, 1, "B001", kalemler, None, "cagri-1", **k)


def test_ayni_urun_farkli_harfle_yazilinca_tek_satir_ve_toplam_stokla_denetlenir():
    c = SahteBag(stok_once=5)
    with pytest.raises(siparis.SiparisHatasi) as e:
        _kaydet(c, [{"urun_kodu": "yag-1", "miktar": 3}, {"urun_kodu": "YAG-1", "miktar": 3}])
    assert e.value.sorunlar[0]["sorun"] == "yetersiz_stok" and c.stok == 5


def test_ayni_urun_iki_satiri_birlesip_tek_kalem_yazilir():
    c = SahteBag(stok_once=10)
    _kaydet(c, [{"urun_kodu": "yag-1", "miktar": 3}, {"urun_kodu": "YAG-1", "miktar": 2}])
    assert [k["m"] for k in c.kalemler] == [5] and c.stok == 5


def test_yaristan_siparis_stogu_tuketmisse_kayit_geri_alinir():
    c = SahteBag(stok_once=5, stok_islemde=1)   # on denetimden sonra baska siparis 4 koli aldi
    with pytest.raises(siparis.SiparisHatasi) as e:
        _kaydet(c, [{"urun_kodu": "YAG-1", "miktar": 3}])
    assert e.value.sorunlar[0] == {"sorun": "yetersiz_stok", "urun_kodu": "YAG-1", "ad": "Yag 5 L", "istenen": 3,
                                   "verilebilecek": 1, "birim": "koli"}
    assert c.stok == 1 and "rollback" in c.adimlar and "commit" not in c.adimlar


def test_kalem_bayinin_soyledigi_adi_saklar():
    c = SahteBag(stok_once=10)
    _kaydet(c, [{"urun_kodu": "YAG-1", "miktar": 1, "bayinin_soyledigi": "besli yag"},
                {"urun_kodu": "yag-1", "miktar": 1, "bayinin_soyledigi": "yag"}])
    assert [k["soz"] for k in c.kalemler] == ["besli yag"]


def test_dogrulanmamis_numara_siparise_yazilir():
    c = SahteBag(stok_once=10)
    _kaydet(c, [{"urun_kodu": "YAG-1", "miktar": 1}], numara_dogrulandi=False)
    assert c.siparis["d"] is False
